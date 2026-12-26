from __future__ import annotations

from ...git import review_refs
from ...git.host_commit import current_branch
from ...storage.worktree_links import same_path


def same_choice(link, payload):
    root, made = link["project_root"], link["source"]
    source = payload.get("source") if isinstance(payload.get("source"), dict) else {}
    kind = source.get("kind")
    if kind != made["kind"] or not _same_target(link, payload.get("target")):
        return False
    if kind == "worktree":
        return isinstance(source.get("path"), str) and same_path(source["path"], link["worktree"])
    if kind == "local":
        same = (source.get("branch") or current_branch(root)) == made.get("branch")
    elif kind == "remote":
        ref = review_refs.branch_ref(root, source["branch"]) if source.get("branch") else source.get("ref")
        same = source.get("remote") == made.get("remote") and ref == made.get("ref")
    else:
        same = source.get("remote") == made.get("remote") and source.get("number") == made.get("number")
    commit, started = payload.get("commit"), made.get("commit") or link["fetched_commit"]
    path = payload.get("path")
    return (same and payload.get("branch") == link["branch"] and not (commit and started and commit != started)
            and (not path or same_path(path, link["worktree"])))


def _same_target(link, target):
    if not isinstance(target, dict):
        return True
    root = link["project_root"]
    return (same_path(target.get("path") or root, link["target_root"])
            and (target.get("branch") or current_branch(root)) == link["target_branch"])
