from pathlib import Path

from . import host_commit as git


def status_summary(root):
    try:
        root = Path(root).resolve()
        if not git.is_repo_root(root):
            return None
        branch_res = git.run_git(root, "symbolic-ref", "--short", "-q", "HEAD")
        branch_name = None
        if branch_res.returncode == 0 and branch_res.stdout.strip():
            branch = branch_name = branch_res.stdout.strip()
        elif branch_res.returncode == 1:
            head = git.git_checked(root, "rev-parse", "--short", "HEAD").strip()
            branch = f"분리된 HEAD ({head})" if head else "분리된 HEAD"
        else:
            return None
        unpushed = []
        try:
            push = git._push_status(root, branch_name)
        except git.GitError:
            push = None
        if push is not None:
            note = f" (새 브랜치, {push['remote']}에 없음)" if push["new_branch"] else ""
            unpushed = [f"미푸시: {push['ahead']}{note}"]
        status_lines = git.git_checked(root, "status", "--short").splitlines()
        shown_status = status_lines[:20]
        if len(status_lines) > 20:
            shown_status.append(f"외 {len(status_lines) - 20}개")
        log_lines = git.git_checked(root, "log", "--oneline", "-5").splitlines()
        return "\n".join([
            f"브랜치: {branch}", *unpushed, "작업 트리:",
            *(shown_status or ["변경 없음"]), "최근 커밋:",
            *(log_lines or ["커밋 없음"]),
        ])
    except Exception:
        return None
