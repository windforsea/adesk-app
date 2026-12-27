from pathlib import Path

from ..cli_runner.process import process_alive
from ..fileio import atomic_json, read_json
from . import delegation_states


def wave_ended(batch_path):
    return wave_status(batch_path)[0]


def _read_runner(batch_path):
    return read_json(Path(batch_path).with_suffix("") / "runner.pid.json")


def _runner_alive(runner):
    return process_alive(runner.get("pid"), runner.get("pid_created_at", runner.get("created_at")))


def _any_item_alive(items):
    return any(isinstance(item, dict) and process_alive(item.get("pid"), item.get("pid_created_at"))
               for item in items)


def wave_status(batch_path):
    if batch_path is None:
        return True, None
    batch = read_json(batch_path)
    if not isinstance(batch, dict):
        return not Path(batch_path).exists(), None
    if not delegation_states.is_batch_terminal(batch):
        return False, batch
    runner = _read_runner(batch_path)
    if isinstance(runner, dict) and _runner_alive(runner):
        return False, batch
    return not _any_item_alive(batch.get("items") or []), batch


def cancel_dead_wave(batch_path):
    batch = read_json(batch_path)
    if not isinstance(batch, dict) or delegation_states.is_batch_terminal(batch):
        return False
    runner = _read_runner(batch_path)
    if not isinstance(runner, dict) or type(runner.get("pid")) is not int or runner["pid"] <= 0:
        return False
    items = [item for item in batch.get("items") or [] if isinstance(item, dict)]
    if _runner_alive(runner) or _any_item_alive(items):
        return False
    for item in items:
        if delegation_states.is_item_active(item):
            delegation_states.transition_item(item, delegation_states.ITEM_CANCELLED)
    delegation_states.transition_batch(batch, delegation_states.BATCH_CANCELLED)
    atomic_json(batch_path, batch)
    return True


def cancel_dead_waves(runtime_dir):
    try:
        for path in (runtime_dir / "delegation_batches").iterdir():
            if path.suffix == ".json":
                cancel_dead_wave(path)
    except OSError:
        return


def request_waves_ended(runtime_dir):
    folder = runtime_dir / "delegation_batches"
    try:
        return all(wave_ended(path) for path in folder.iterdir() if path.suffix == ".json")
    except FileNotFoundError:
        return True
    except OSError:
        return False
