# -*- coding: utf-8 -*-
from __future__ import annotations

from ...plan import step_states
from ...conversation.basics import all_messages
from ...conversation.prompt_files import read_section
from ...plan import document as plan_document, progress as plan_progress
from ..core import now_iso
from .other_attempts import prompt as other_attempts_prompt

FRONT = "앞 단계들이 바꾼 파일"
PREVIOUS = "이 단계의 이전 시도가 남긴 파일"
BOTH = "앞 단계와 이전 시도가 모두 바꾼 파일"


def context(questions, answer, files):
    return dict(at=now_iso(), questions=list(questions or []), answer=answer or "", files=list(files or []))


def resubmit_attempt(proposal, changes):
    question = (changes or {}).get("question")
    if not question:
        return None
    numbers = {s["key"]: s["number"] for s in plan_document.load(proposal)["steps"]}
    key = question.get("step")
    following = plan_progress.next_step(proposal)
    if key not in numbers or following is None or following["key"] == key:
        return None
    if not proposal.get("plan_progress"):
        proposal["plan_progress"] = plan_progress.initial(proposal)
    step = proposal["plan_progress"]["steps"][key]
    if step["state"] in step_states.DONE:
        return None
    step["return_context"] = context(question.get("questions"), "", [])


def take(state, proposal, request):
    steps = (proposal.get("plan_progress") or {}).get("steps", {})
    saved = steps.get(request.get("target_step"), {}).pop("return_context", None)
    if not saved:
        return False
    reports = {m["id"]: m for m in all_messages(state)}
    front = []
    for item in steps.values():
        report = reports.get(item.get("review_message_id"))
        if item.get("state") in step_states.DONE and report and report.get("created_at", "") > saved["at"]:
            front.extend((report.get("evidence") or {}).get("changed_files") or [])
    front = list(dict.fromkeys(front))
    both = [path for path in front if path in saved["files"]]
    request["step_return"] = dict(front=[p for p in front if p not in both],
                                  previous=[p for p in saved["files"] if p not in both], both=both,
                                  questions=saved["questions"], answer=saved["answer"])
    request.pop("continue_applicant_session", None)
    request.pop("continue_session_id", None)
    return True


def prompt(request):
    text = other_attempts_prompt(request)
    back = request.get("step_return")
    if not back:
        return text
    lines = [read_section("4_step.md", "step_return")]
    lines += [f"{label}: " + ", ".join(back[key])
              for label, key in ((FRONT, "front"), (PREVIOUS, "previous"), (BOTH, "both")) if back[key]]
    if back["questions"]:
        lines.append("이전 질문:\n" + "\n".join(back["questions"]))
    if back["answer"]:
        lines.append("이전 답:\n" + back["answer"])
    return text + "\n".join(lines) + "\n"
