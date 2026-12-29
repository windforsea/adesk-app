from pathlib import Path

from . import sources as plan_sources


def operation_scope(root, data_root, proposal, target_step=None):
    from . import document as plan_document, progress as plan_progress
    paths = []
    if proposal.get("plan_path"):
        paths = [proposal["plan_path"]]
        try:
            document = plan_document.load(proposal)
            loaded = document
        except (ValueError, OSError):
            document = dict(steps=[])
            loaded = None
        target = target_step or (proposal.get("plan_progress") or {}).get("target_step")
        step = (next((s for s in document["steps"] if s["key"] == target), None) if target else
                plan_progress.next_step(proposal, document=loaded) if proposal.get("approval_id") else
                next(iter(document["steps"]), None))
        if step:
            paths.extend(step.get("files", []))
    return dict(data_root=str(Path(data_root).resolve()), plan_paths=paths)


def other_plan_path(root, path, scope, *, resolved_target=None, plans_folder=None, included_paths=None):
    root_path = Path(root)
    target = (root_path / path).resolve() if resolved_target is None else resolved_target
    folder = (root_path.resolve() / "adk" / "plans") if plans_folder is None else plans_folder
    if not target.is_relative_to(folder) or target.suffix.lower() != ".md":
        return False
    included = ({(root_path / p).resolve() for p in scope.get("plan_paths", [])}
                if included_paths is None else included_paths)
    return target not in included


def path_for(root, proposal):
    return plan_sources.validate_plan_path(root, proposal["plan_path"])


def content(proposal):
    return path_for(proposal["project_root"], proposal).read_text(encoding="utf-8", errors="replace")


def owned_paths(root, proposals):
    result = []
    for proposal in proposals:
        try:
            if path_for(root, proposal).is_file():
                result.append(proposal["plan_path"])
        except (KeyError, ValueError, OSError):
            continue
    return list(dict.fromkeys(result))


def cleanup(root, proposal, *, retain=False):
    path = path_for(root, proposal)
    record = dict(proposal.get("plan_file") or {})
    if not path.exists():
        return dict(record, status="cleaned", error=None)
    if record.get("status") == "cleaned" or proposal.get("retain_plan_file", retain):
        return dict(record, status="retained", error=None)
    path.unlink()
    return dict(record, status="cleaned", error=None)

