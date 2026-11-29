from __future__ import annotations

import argparse
import importlib.util
from contextlib import nullcontext
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def load_format():
    for path in (HERE / "plan_format.py", HERE.parent / "src" / "plan" / "plan_format.py"):
        if path.is_file():
            spec = importlib.util.spec_from_file_location("plan_format", path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module
    raise SystemExit("plan_format.py를 찾지 못했습니다.")


def check(path, plan_format):
    path = Path(path).resolve()
    if path.suffix != ".md" or path.parent.name != "plans" or path.parent.parent.name != "adk":
        return "신청 파일은 프로젝트의 adk/plans/<이름>.md에 두어야 합니다."
    try:
        document = plan_format.parse(path.read_bytes().decode("utf-8", errors="replace"))
        plan_format.lint(document)
    except OSError as err:
        return f"읽기 실패: {err}"
    except ValueError as err:
        return str(err)
    return document


def main(argv=None):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if (HERE.parent / "src" / "texts" / "release_messages.py").is_file():
        sys.path.insert(0, str(HERE.parent / "src" / "storage"))
        sys.path.insert(0, str(HERE.parent / "src" / "texts"))
        from release_messages import release_language, release_text
        language_context = release_language(HERE.parent / "records")
    else:
        release_text = _standalone_text
        language_context = nullcontext()
    with language_context:
        return _run_check(argv, release_text)


def _standalone_text(key, /, **values):
    templates = {
        "plan_check_help": "ADesk 계획서 양식 검사",
        "plan_check_paths": "검사할 계획서 경로",
        "plan_check_counts": "단계 {steps}개, 결정 {decisions}개",
    }
    return templates[key].format(**values)


def _run_check(argv, text):
    parser = argparse.ArgumentParser(description=text("plan_check_help"))
    parser.add_argument("plans", nargs="+", help=text("plan_check_paths"))
    args = parser.parse_args(argv)
    plan_format = load_format()
    failed = False
    for plan in args.plans:
        result = check(plan, plan_format)
        if isinstance(result, str):
            failed = True
            print(f"실패: {plan}: {result}")
        else:
            counts = text("plan_check_counts", steps=len(result["steps"]), decisions=len(result["decisions"]))
            print(f"통과: {plan} ({counts})")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
