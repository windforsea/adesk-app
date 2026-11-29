from __future__ import annotations

from pathlib import Path
import shutil

from ..storage.store_settings import SETTINGS_DEFAULTS

SEED_DIR = Path(__file__).resolve().parents[2] / "data" / "memory_seed"


def prepare_memory_dir(data_dir, settings):
    if settings.get("desk_memory", SETTINGS_DEFAULTS["desk_memory"]) is False:
        return None
    data_dir = Path(data_dir).resolve()
    configured = settings.get("desk_memory_dir", SETTINGS_DEFAULTS["desk_memory_dir"]).strip()
    path = Path(configured).expanduser() if configured else data_dir / "memory"
    if not path.is_absolute():
        path = Path(data_dir) / path
    path = path.resolve()
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(SEED_DIR, path, dirs_exist_ok=False)
    if not path.is_dir():
        raise ValueError("메모리 경로는 폴더여야 합니다.")
    return path
