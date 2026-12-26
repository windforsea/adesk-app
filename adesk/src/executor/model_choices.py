from __future__ import annotations

from copy import deepcopy
from functools import lru_cache
import json
from pathlib import Path
import re

from ..identity import CLI_NAMES
from ..storage.store_settings import REPLACED_MODELS

_EFFORT_ORDER = ("none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra")
EFFORTS = set(_EFFORT_ORDER)
_AGY_MODEL = re.compile(rf"(gemini-.+)-({'|'.join(_EFFORT_ORDER)})")
_VERSION = re.compile(r"\d+(?:\.\d+)*")
_DATE = re.compile(r"\d{8}")


@lru_cache(maxsize=1)
def _catalog_text():
    source = Path(__file__).resolve().parents[2] / "static/js/common/model_catalog.js"
    script = source.read_text(encoding="utf-8", errors="replace")
    return script.split("const MODEL_CATALOG = JSON.parse(`", 1)[1].split("`);", 1)[0]


def default_choices():
    return json.loads(_catalog_text())


def _family(cli, model):
    if cli == "grok":
        return model, ()
    names, version = [], []
    for part in model.split("-")[1:]:
        if _DATE.fullmatch(part):
            continue
        if _VERSION.fullmatch(part):
            version.extend(int(number) for number in part.split("."))
        else:
            names.append(part)
    return "-".join(names) or model, tuple(version)


def _listed(cli, entry):
    models, details = entry["models"], entry.get("details") or {}
    if cli != "agy":
        for model, efforts in models.items():
            info = details.get(model) or {}
            if not info.get("old"):
                yield model, efforts or [], info.get("name")
        return
    grouped = {}
    for match in filter(None, map(_AGY_MODEL.fullmatch, models)):
        grouped.setdefault(match[1], []).append(match[2])
    for model, efforts in grouped.items():
        yield model, sorted(efforts, key=_EFFORT_ORDER.index), None


def _latest(cli, entry, default_ids):
    latest = {}
    for model, efforts, name in _listed(cli, entry):
        efforts = [effort for effort in efforts if effort in EFFORTS]
        if model in REPLACED_MODELS or not efforts:
            continue
        family, version = _family(cli, model)
        rank = (version, model in default_ids)
        if family not in latest or rank > latest[family][0]:
            latest[family] = rank, model, efforts, name
    return latest


def _new_row(cli, family, found, discussion):
    (version, _), model, efforts, name = found
    if cli == "grok":
        name = name or model
    elif cli != "claude" or not name:
        words = " ".join(word.capitalize() for word in family.split("-"))
        name = " ".join(filter(None, (words, ".".join(map(str, version)))))
    return dict(id=model, label=name, efforts=efforts, discussion=discussion, new=True)


def _cli_choices(cli, defaults, entry):
    by_id = {row["id"]: row for row in defaults}
    latest = _latest(cli, entry, by_id)
    rows = []
    for row in defaults:
        family = _family(cli, row["id"])[0]
        found = latest.pop(family, None)
        if found is not None:
            rows.append(by_id.get(found[1]) or _new_row(cli, family, found, row["discussion"]))
    rows.extend(by_id.get(found[1]) or _new_row(cli, family, found, True) for family, found in latest.items())
    return rows


def selectable_models(defaults, saved):
    result = {}
    for name, cli in CLI_NAMES.items():
        base = defaults.get(name, [])
        entry = saved.get(cli)
        result[name] = deepcopy((_cli_choices(cli, base, entry) if entry else None) or base)
    return result
