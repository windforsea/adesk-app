from __future__ import annotations

from pathlib import Path
import re
import threading
import time

from ..storage.store_settings import SETTINGS_DEFAULTS
from ..texts import server_text
from .prompt_files import render_prompt

SKILL_FILE = "SKILL.md"
DESCRIPTION_LIMIT = 300
DESCRIBED_LIMIT = 40
READ_WAIT_SECONDS = 1.0
_BLOCK_INDICATOR = re.compile(r"[>|][+-]?")
_LOCK = threading.Lock()
_READERS = {}
_CACHE = {}


def _configured_dir(data_dir, settings):
    if settings.get("desk_skills", SETTINGS_DEFAULTS["desk_skills"]) is False:
        return None
    data_dir = Path(data_dir).absolute()
    configured = settings.get("desk_skills_dir", SETTINGS_DEFAULTS["desk_skills_dir"]).strip()
    path = Path(configured).expanduser() if configured else data_dir / "skills"
    return path if path.is_absolute() else data_dir / path


def skills_path(data_dir, settings):
    path = _configured_dir(data_dir, settings)
    return None if path is None else path.resolve()


def prepare_skills_dir(data_dir, settings):
    path = skills_path(data_dir, settings)
    if path is None:
        return None
    if not path.exists():
        path.mkdir(parents=True, exist_ok=True)
    if not path.is_dir():
        raise ValueError(server_text(None, "settings_desk_skills_folder"))
    return path


def _front_matter(path):
    with path.open(encoding="utf-8-sig", errors="replace") as lines:
        if lines.readline().strip() != "---":
            return []
        head = []
        for line in lines:
            if line.rstrip() == "---":
                return head
            head.append(line.rstrip("\r\n"))
    return []


def _description(head):
    for index, line in enumerate(head):
        if not line.startswith("description:"):
            continue
        value = line.partition(":")[2].strip()
        rest = []
        for following in head[index + 1:]:
            if following.strip() and not following.startswith((" ", "\t")):
                break
            rest.append(following.strip())
        if _BLOCK_INDICATOR.fullmatch(value):
            value = " ".join(rest)
        else:
            value = " ".join([value, *rest]).strip()
            quote = value[:1]
            if quote in ("'", '"'):
                if len(value) < 2 or not value.endswith(quote):
                    return ""
                value = value[1:-1]
                value = value.replace("''", "'") if quote == "'" else re.sub(r'\\(["\\])', r"\1", value)
        return " ".join(value.split())
    return ""


def list_skills(folder):
    try:
        children = sorted(Path(folder).iterdir(), key=lambda child: child.name)
    except (FileNotFoundError, NotADirectoryError):
        return []
    skills = []
    for child in children:
        if child.name.startswith("."):
            continue
        skill = child / SKILL_FILE
        try:
            if not skill.is_file():
                continue
        except OSError:
            continue
        try:
            description = _description(_front_matter(skill))
        except OSError:
            description = ""
        skills.append((child.name, description))
    return skills


def _load(key, prepare):
    try:
        if prepare is not None:
            prepare()
        skills = list_skills(key)
    except (OSError, ValueError, RuntimeError):
        return
    with _LOCK:
        _CACHE[key] = skills


def _start_reader(key, prepare=None):
    with _LOCK:
        reader = _READERS.get(key)
        if reader is None or not reader.is_alive():
            reader = threading.Thread(target=_load, args=(key, prepare), daemon=True, name="desk-skills-read")
            _READERS[key] = reader
            reader.start()
    return reader


def _read_folders(folders):
    readers = [_start_reader(key, prepare) for key, prepare in folders]
    deadline = time.monotonic() + READ_WAIT_SECONDS
    for reader in readers:
        reader.join(max(deadline - time.monotonic(), 0))
    with _LOCK:
        return [_CACHE.get(key) for key, _ in folders]


def _skill_groups(data_dir, settings, project_root):
    sections, folders, unread = [], [], False
    if project_root:
        project = Path(project_root).absolute() / ".agents" / "skills"
        sections.append("skills_project")
        folders.append((str(project), None))
    try:
        shared = _configured_dir(data_dir, settings)
    except (OSError, RuntimeError):
        unread = True
    else:
        snapshot = dict(settings)
        sections.append("skills_shared")
        folders.append((str(shared), lambda: prepare_skills_dir(data_dir, snapshot)))
    seen, groups, described = set(), [], 0
    for section, (folder, _), skills in zip(sections, folders, _read_folders(folders)):
        if skills is None:
            unread = True
            continue
        lines = []
        for name, description in skills:
            if name in seen:
                continue
            seen.add(name)
            described += 1
            text = description[:DESCRIPTION_LIMIT] if described <= DESCRIBED_LIMIT else ""
            lines.append(f"- {name}: {text}" if text else f"- {name}")
        if lines:
            groups.append("\n".join([render_prompt("2_chat.md", section, value_0=folder), *lines]))
    return "\n".join(groups), unread


def skills_block(data_dir, settings, project_root=""):
    none_line = render_prompt("2_chat.md", "skills_none")
    if settings.get("desk_skills", SETTINGS_DEFAULTS["desk_skills"]) is False:
        return none_line
    groups, unread = _skill_groups(data_dir, settings, project_root)
    if groups:
        return render_prompt("2_chat.md", "skills", value_0=groups)
    return "" if unread else none_line


def delegate_skills_block(data_dir, settings, project_root=""):
    if settings.get("desk_skills", SETTINGS_DEFAULTS["desk_skills"]) is False:
        return ""
    groups, _ = _skill_groups(data_dir, settings, project_root)
    return render_prompt("8_delegate.md", "skills", value_0=groups) if groups else ""
