from __future__ import annotations

from ..texts import server_text
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re

from ..cli_runner.defaults import DEFAULT_ENGINE_EFFORTS
from ..cli_runner.validation import resolve_effective_model
from ..fileio import atomic_json
from ..identity import CLI_NAMES

CLIS = tuple(CLI_NAMES.values())
LIST_TTL = timedelta(hours=12)
FAILURE_TTL = timedelta(days=7)
MODEL_ERRORS = {
    "agy": ("Unknown model ID:", "The requested model was not found, or your project does not have access to it."),
    "claude": ("There's an issue with the selected model", "model_not_found"),
    "codex": ("model is not supported when using Codex with a ChatGPT account",),
    "grok": ("Cannot use this model:",),
}
AGY_EFFORTS = ("none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra")
_UNSET = object()


def parse_agy_models(text):
    if not isinstance(text, str):
        return None
    ids = [line.split("\t", 1)[0] for line in text.splitlines()
           if re.match(r"^[A-Za-z0-9][A-Za-z0-9._-]*\t", line)]
    return list(dict.fromkeys(ids)) or None


def parse_codex_model_list(pages):
    if not isinstance(pages, list) or not 1 <= len(pages) <= 5:
        return None
    models, details = {}, {}
    cursors = set()
    for index, page in enumerate(pages):
        if not isinstance(page, dict) or not isinstance(page.get("data"), list) or not page["data"]:
            return None
        cursor = page.get("nextCursor")
        if cursor is not None and (not isinstance(cursor, str) or not cursor or cursor in cursors):
            return None
        if bool(cursor) != (index < len(pages) - 1):
            return None
        cursors.add(cursor)
        for row in page["data"]:
            if not isinstance(row, dict) or not isinstance(row.get("id"), str) or not row["id"]:
                return None
            efforts = row.get("supportedReasoningEfforts")
            if not isinstance(efforts, list) or any(
                not isinstance(item, dict) or not isinstance(item.get("reasoningEffort"), str)
                or not item["reasoningEffort"] for item in efforts
            ):
                return None
            values = models.setdefault(row["id"], [])
            values.extend(item["reasoningEffort"] for item in efforts if item["reasoningEffort"] not in values)
            info = details.setdefault(row["id"], dict(name=None, old=True))
            info["old"] = info["old"] and row.get("hidden") is True
    return models, details


def parse_claude_model_list(rows):
    if not isinstance(rows, list) or not rows:
        return None
    models, details = {}, {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("resolvedModel"), str) or not row["resolvedModel"]:
            return None
        model, efforts = row["resolvedModel"], row.get("supportedEffortLevels", [])
        if not isinstance(efforts, list) or any(not isinstance(e, str) or not e for e in efforts):
            return None
        values = models.setdefault(model, [])
        values.extend(effort for effort in efforts if effort not in values)
        info = details.setdefault(model, dict(name=None, old=True))
        info["old"] = info["old"] and row.get("overflow") is True
        name = row.get("displayName")
        if row.get("value") != "default" and isinstance(name, str) and name:
            info["name"] = info["name"] or name
    return models, details


def parse_grok_model_list(state):
    rows = state.get("availableModels") if isinstance(state, dict) else None
    if not isinstance(rows, list) or not rows:
        return None
    models, details = {}, {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("modelId"), str) or not row["modelId"]:
            return None
        meta = row.get("_meta")
        fixed = isinstance(meta, dict) and meta.get("supportsReasoningEffort") is False
        name = row.get("name")
        models[row["modelId"]] = ["none" if fixed else DEFAULT_ENGINE_EFFORTS["Grok"]]
        details[row["modelId"]] = dict(name=name if isinstance(name, str) and name else None, old=False)
    return models, details


def is_model_unavailable_error(cli, text):
    return isinstance(text, str) and any(marker in text for marker in MODEL_ERRORS.get(cli, ()))


def _timestamp(value):
    try:
        parsed = datetime.fromisoformat(value)
        return parsed if parsed.tzinfo is not None else None
    except (TypeError, ValueError):
        return None


def load_known_models(document=None):
    try:
        if document is None:
            document = json.loads((Path(__file__).resolve().parents[2] / "data/model_cli_map.json").read_text(
                encoding="utf-8", errors="replace"))
        known = {cli: set() for cli in CLIS}
        for row in document["models"].values():
            cli, model = row["cli"], row["model"]
            if cli == "agy":
                for effort in AGY_EFFORTS:
                    try:
                        known[cli].add(resolve_effective_model(model, effort))
                    except ValueError:
                        pass
            else:
                known[cli].add(model)
        return known
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


class AvailabilityCache:
    def __init__(self, path, *, known_models=None, clock=None):
        self.path = Path(path)
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._known = load_known_models() if known_models is None else known_models
        self._data = {"version": 1, "clis": {}, "failures": []}
        try:
            value = json.loads(self.path.read_text(encoding="utf-8", errors="replace"))
            if (isinstance(value, dict) and type(value.get("version")) is int and value["version"] == 1
                    and isinstance(value.get("clis"), dict) and isinstance(value.get("failures"), list)):
                for cli, entry in value["clis"].items():
                    if cli in CLIS and self._valid_entry(cli, entry):
                        self._data["clis"][cli] = {key: deepcopy(entry.get(key)) for key in
                            ("status", "fetched_at", "expires_at", "plan", "models")}
                        if "details" in entry:
                            self._data["clis"][cli]["details"] = deepcopy(entry["details"])
                self._data["failures"] = [deepcopy(f) for f in value["failures"] if self._valid_failure(f)]
        except (OSError, ValueError):
            pass

    def _valid_models(self, cli, models):
        return (isinstance(models, dict) and bool(models)
                and all(isinstance(key, str) and bool(key) and (value is None and cli not in ("codex", "grok")
                    or isinstance(value, list) and all(isinstance(e, str) and bool(e) for e in value))
                    for key, value in models.items())
                and (cli == "grok" or bool(set(models) & set(self._known.get(cli, ())))))

    def _valid_details(self, details):
        return isinstance(details, dict) and all(
            isinstance(info, dict) and type(info.get("old")) is bool
            and (info.get("name") is None or isinstance(info["name"], str))
            for info in details.values())

    def _valid_entry(self, cli, entry):
        if not isinstance(entry, dict) or entry.get("status") not in ("fresh", "error", "unknown"):
            return False
        if entry.get("plan") is not None and not isinstance(entry["plan"], str):
            return False
        if "details" in entry and not self._valid_details(entry["details"]):
            return False
        if entry.get("models") is None:
            return entry.get("fetched_at") is None and entry.get("expires_at") is None
        fetched, expires = _timestamp(entry.get("fetched_at")), _timestamp(entry.get("expires_at"))
        return bool(fetched and expires and fetched < expires <= fetched + LIST_TTL
                    and self._valid_models(cli, entry["models"]))

    def _valid_failure(self, failure):
        if not isinstance(failure, dict):
            return False
        observed, expires = _timestamp(failure.get("observed_at")), _timestamp(failure.get("expires_at"))
        return (failure.get("cli") in CLIS and isinstance(failure.get("model"), str) and bool(failure["model"])
                and isinstance(failure.get("source"), str) and bool(observed and expires)
                and observed < expires <= observed + FAILURE_TTL)

    def _failures(self):
        now = self._clock()
        return [f for f in self._data["failures"] if _timestamp(f["observed_at"]) <= now < _timestamp(f["expires_at"])]

    def _save(self):
        self._data["failures"] = self._failures()
        try:
            atomic_json(self.path, self._data)
        except OSError:
            pass

    def needs_refresh(self, cli):
        entry = self._data["clis"].get(cli, {})
        expires, fetched = _timestamp(entry.get("expires_at")), _timestamp(entry.get("fetched_at"))
        return not (expires and fetched and fetched <= self._clock() < expires and entry.get("models")
                    and self._detailed(cli, entry))

    def _detailed(self, cli, entry):
        return cli == "agy" or "details" in entry

    def saved_lists(self):
        return {cli: deepcopy(entry) for cli, entry in self._data["clis"].items()
                if entry.get("models") and self._detailed(cli, entry)}

    def expire(self, cli):
        if self.needs_refresh(cli):
            return
        entry, now = self._data["clis"][cli], self._clock()
        fetched = min(_timestamp(entry["fetched_at"]), now - timedelta(microseconds=1))
        entry.update(fetched_at=fetched.isoformat(), expires_at=now.isoformat())
        self._save()

    def update(self, cli, models, *, plan=_UNSET, invalid=False, details=None):
        if cli not in CLIS:
            raise ValueError(server_text(None, "cli_unsupported"))
        now = self._clock()
        entry = self._data["clis"].setdefault(cli, dict(status="unknown", fetched_at=None,
                                                     expires_at=None, plan=None, models=None))
        if plan is not _UNSET:
            if entry["plan"] != plan:
                self._data["failures"] = [f for f in self._failures() if f["cli"] != cli]
            entry["plan"] = plan
        if invalid or models is not None and not self._valid_models(cli, models):
            entry.update(status="unknown", fetched_at=None, expires_at=None, models=None)
            entry.pop("details", None)
        elif models is None:
            entry["status"] = "error"
        else:
            entry.update(status="fresh", fetched_at=now.isoformat(), expires_at=(now + LIST_TTL).isoformat(),
                         models=deepcopy(models))
            if cli != "agy":
                entry["details"] = deepcopy(details or {})
            def confirmed(failure):
                model = failure["model"]
                return (failure["cli"] == cli and _timestamp(failure["observed_at"]) < now
                        and (model in models or cli == "agy" and model.lower().startswith("gemini-")
                             and any(model + "-" + effort in models for effort in AGY_EFFORTS)))
            self._data["failures"] = [f for f in self._failures() if not confirmed(f)]
        self._save()

    def record_failure(self, cli, model, source):
        now = self._clock()
        failure = dict(cli=cli, model=model, source=source, observed_at=now.isoformat(),
                       expires_at=(now + FAILURE_TTL).isoformat())
        if not self._valid_failure(failure):
            raise ValueError(server_text(None, "executor_failure_record_invalid"))
        self._data["failures"] = [f for f in self._failures() if (f["cli"], f["model"]) != (cli, model)]
        self._data["failures"].append(failure)
        self._save()

    def clear(self, cli):
        self._data["clis"].pop(cli, None)
        self._data["failures"] = [f for f in self._failures() if f["cli"] != cli]
        self._save()

    def judge(self, cli, model, effort):
        try:
            effective = resolve_effective_model(model, effort) if cli == "agy" else model
        except (ValueError, AttributeError):
            return None
        if any(f["cli"] == cli and f["model"] in (model, effective) for f in self._failures()):
            return False
        if self.needs_refresh(cli):
            return None
        models = self._data["clis"][cli]["models"]
        return effective in models and (cli not in ("codex", "grok") or effort in models[effective])

    def summary(self):
        result = {}
        for cli in CLIS:
            entry = self._data["clis"].get(cli, {})
            result[cli] = dict(status=entry.get("status", "unknown"), fetched_at=entry.get("fetched_at"),
                               models=None if self.needs_refresh(cli) else deepcopy(entry["models"]))
            if result[cli]["models"] is None and result[cli]["status"] == "fresh":
                result[cli]["status"] = "expired"
        result["failures"] = deepcopy(self._failures())
        return result
