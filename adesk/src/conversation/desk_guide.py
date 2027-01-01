from __future__ import annotations

import asyncio
from collections import defaultdict
from functools import cache
from . import request_states
from .basics import all_messages
from ..plan import step_states
import json
from pathlib import Path
import sys

from ..project import project_map
from ..project.rooms_state import active_room_id, find_room, hub_room
from ..plan import board_files as plan_board_files, lifecycle as plan_lifecycle, progress as plan_progress
from ..identity import operator_name
from ..plan.lifecycle import waiting_question
from ..plan.applicant import is_applicant_call
from ..plan.proposals_state import all_proposals
from ..plan.resume import stopped_kind
from ..message_rules import marker_list_line
from ..texts import server_text
from ..storage.store_settings import get_settings, is_test_enabled, setting_value
from .prompt_files import plan_key_values, read_section, render_prompt
from .applicant_guide import applicant_usage_set, task_resume_rule, FINISHED_STEP_REDO_RULE
from .prompt_items import (
    ARTIFACT_PREVIEW_RULE,
    GUIDE_DIR,
    OUTPUT_FOLDER_RULE,
    TASK_GIT_RULE,
    TASK_PROTECTED_RULE,
    task_outside_files_rule,
    TASK_ASSERTION_REPORT_RULE,
    TASK_TEST_GUIDE,
)
from .work_rules import work_guide, work_rules_block
from . import desk_rules, desk_skills
from .desk_memory import cached_frequent_entries, frequent_entries

CALL_KINDS = ("대화", "토의")
PLAIN_REPLY_RULE = read_section("2_chat.md", "reply")
MARKER_FORMAT_RULE = read_section("2_chat.md", "markers")
COMMAND_CHECK_SECONDS = 300
_PRODUCT_ROOT = Path(__file__).resolve().parents[2]
PROGRAM_GUIDE = _PRODUCT_ROOT / "data" / "guides" / "managed-programs.md"
WORKTREE_GUIDE = _PRODUCT_ROOT / "data" / "guides" / "worktree.md"


def program_rule() -> str:
    return render_prompt("2_chat.md", "programs", value_0=PROGRAM_GUIDE)


def chat_delegation_rule() -> str:
    return render_prompt("2_chat.md", "delegation", value_0=COMMAND_CHECK_SECONDS, value_1=program_rule())


def reply_language(settings) -> str:
    return server_text(settings, "prompt_reply_language")


def identity_line(settings, name, agent_id) -> str:
    user = operator_name(settings, None)
    address = (server_text(settings, "prompt_user_address", user=user) if user
               else server_text(settings, "prompt_user_address_unnamed"))
    return render_prompt(name, "identity", agent_id=agent_id, user=operator_name(settings),
                         address=address, reply_language=reply_language(settings))


def chat_progress_rule(settings) -> str:
    return render_prompt("2_chat.md", "progress", reply_language=reply_language(settings))


def progress_rule(settings) -> str:
    return f"{chat_progress_rule(settings)} {read_section('3_task.md', 'progress_report')}"


REPORT_CHECKS = read_section("3_task.md", "report_checks")
REPORT_RULES = read_section("3_task.md", "report_rules")
CHECKS_RULE = read_section("3_task.md", "checks_rule")
VERIFICATION_OFF_RULE = read_section("3_task.md", "verification_off")
GIT_ABSENT_FILES_RULE = read_section("3_task.md", "git_absent")


def report_line(test_required, *, settings=None, git=True):
    checks = f", {REPORT_CHECKS}" if test_required else ""
    example_checks = read_section("3_task.md", "retry_example_checks") + "\n" if test_required else ""
    language = reply_language(settings)
    git_rule = f" {render_prompt('3_task.md', 'report_git', reply_language=language)}" if git else ""
    example_commit = read_section("3_task.md", "report_git_example") if git else ""
    return (render_prompt("3_task.md", "report", value_0=checks, value_1=example_checks + example_commit,
                          value_2=git_rule, reply_language=language))


def delegate_python():
    python = Path(sys.executable)
    if python.name.lower() == "adesk.exe" and python.parent.name.lower() == "runtime":
        return str(python.with_name("pythonw.exe"))
    return sys.executable


def _python():
    python = Path(delegate_python())
    if python.name.lower() == "pythonw.exe":
        python = python.with_name("python.exe")
    return python


def verification_command(project_root, task_id):
    tool = _PRODUCT_ROOT / "scripts" / "verify_changes.py"
    return [str(_python()), str(tool), "--root", str(project_root), "--task", task_id]


def call_tools_guide(state, channel, *, task=False):
    if channel is None or not channel.active:
        return ""
    line = channel.prompt_line()
    room = find_room(state, channel.room_id)
    if not room or room.get("hub") or setting_value(state, "ai_messages", True) is False:
        return line
    command = [str(_python()), str(_PRODUCT_ROOT / "scripts" / "ai_message.py"), str(channel.requests_dir)]
    guide = render_prompt("2_chat.md", "ai_message_tool", value_0=json.dumps(command, ensure_ascii=False),
                          value_1=GUIDE_DIR / "ai-messages.md")
    if task:
        guide += "\n" + read_section("3_task.md", "ai_message_scope")
    return f"{line}\n{guide}"


def chat_find_command(project_root, room_id):
    tool = _PRODUCT_ROOT / "scripts" / "chat_find.py"
    return [str(_python()), str(tool), str(Path(project_root) / "adk" / "chat" / room_id)]


def chat_find_text(project_root, room_id):
    return json.dumps(chat_find_command(project_root, room_id), ensure_ascii=False)


def verification_guide(project_root, task_id, *, scope=None):
    command = verification_command(project_root, task_id)
    if scope:
        command.extend(["--scope", scope])
    return render_prompt("3_task.md", "verification", value_0=json.dumps(command, ensure_ascii=False))


def _running_tasks(state, room_id=None):
    running_ids = {run.get("id") for run in state.get("runs", []) if run.get("status") == request_states.RUNNING}
    return (request for request in reversed(state.get("requests", []))
            if request.get("kind") == "task" and room_id in (None, request.get("room_id"))
            and request.get("status") == request_states.RUNNING and request.get("run_id") in running_ids)


def running_task(state, room_id=None, proposal_id=None):
    return next((task for task in _running_tasks(state, room_id)
                 if proposal_id in (None, task.get("proposal_id"))), None)


def waiting_step(state, room_id):
    for proposal in reversed(all_proposals(state)):
        progress = proposal.get("plan_progress") or {}
        if (proposal.get("room_id") == room_id and proposal.get("status") == "completed"
                and progress.get("execution") == "completed"
                and progress.get("steps", {}).get(progress.get("target_step"), {}).get("state") in step_states.DONE
                and proposal.get("plan_lifecycle", {}).get("state") not in plan_lifecycle.CLOSED
                and plan_lifecycle.ended(state, proposal)):
            step = plan_progress.next_step(proposal)
            if step:
                return proposal, step
            report = next((m for m in reversed(state.get("messages", []))
                             if m.get("proposal_id") == proposal["id"] and m.get("run_id") == proposal.get("run_id")
                             and m.get("plan_result")), None)
            if report and (report["plan_result"].get("review") == "pending") and report.get("relay_final_hold"):
                return proposal, None
    return None




def implementation_state_line(state, room_id, *, call="relay", request=None, get_waiting=None,
                              proposals=None, running_tasks=None, get_stop=stopped_kind):
    relay = call == "relay"
    task = next(iter(running_tasks), None) if running_tasks is not None else running_task(state)
    if task:
        if not relay and not is_applicant_call(state, task, request):
            return read_section("2_chat.md", "state_consult")
        step = task.get("target_step")
        target = f"{step}단계" if step else "구현 작업"
        if any(run.get("id") == task.get("run_id") and run.get("task_stop_waiting") for run in state.get("runs", [])):
            return render_prompt("5_relay.md", "state_paused", value_0=target + ("를" if step else "을"))
        return render_prompt("5_relay.md", "state_running", value_0=target)
    items = all_proposals(state) if proposals is None else proposals
    if any(p.get("room_id") == room_id and (relay or is_applicant_call(state, p, request))
           and get_stop(state, p) in ("boundary", "retry", "rework")
           for p in items):
        return read_section("5_relay.md", "state_stopped")
    waiting = get_waiting() if get_waiting else waiting_step(state, room_id)
    if waiting and not relay and not is_applicant_call(state, waiting[0], request):
        waiting = None
    if waiting and waiting[1] is None:
        return read_section("5_relay.md", "state_last")
    boundary = (waiting or [{}])[0].get("step_boundary") or {}
    if waiting and boundary.get("state") == "held":
        return (render_prompt("5_relay.md", "state_held", value_0=f"{boundary['done_number']}", value_1=f"{waiting[1]['number']}"))
    if waiting:
        return render_prompt("5_relay.md", "state_waiting", value_0=waiting[1]["number"])
    return ""


def _own_hub_name(settings):
    return settings.get("worker") or server_text(settings, "default_user_name")


def hub_ids(state, room_id):
    settings = get_settings(state)
    ids = defaultdict(set)
    ids[_own_hub_name(settings)].add(settings.get("pc_id"))
    for member in state.get("hub_participants", []):
        ids[member["name"]].add(member["pc_id"])
    for message in all_messages(state):
        if message.get("room_id") == room_id and (remote := message.get("remote")):
            ids[remote["name"]].add(remote["pc_id"])
    return ids


def _display_name(ids, person):
    name, pc_id = person["name"], person["pc_id"]
    duplicated = bool(ids[name] and ids[name] != {pc_id})
    return f"{name} {pc_id[:4]}" if duplicated else name


def hub_display_name(state, room_id, person, *, ids=None):
    return _display_name(hub_ids(state, room_id) if ids is None else ids, person)


def _hub_paths(state, name, root, room_id, hub, *, ids=None):
    project = Path(root).resolve()
    settings = get_settings(state)
    members = state.get("hub_participants", [])
    if ids is None:
        ids = hub_ids(state, room_id)
    own = (next((member for member in members if member["pc_id"] == settings.get("pc_id")), None)
           or dict(name=_own_hub_name(settings), pc_id=settings.get("pc_id")))

    def person(member):
        return [_display_name(ids, member), (member.get("branch") or {}).get("branch")]

    return render_prompt(name, "hub_paths", project_root=project, work_root=hub["worktree"],
                         chat_path=project / "adk" / "chat" / room_id / "chat.md",
                         value_0=json.dumps([person(member) for member in members], ensure_ascii=False),
                         value_1=hub["remote"], value_2=hub["base"],
                         value_3=json.dumps(person(own), ensure_ascii=False))


def hub_paths_line(state, name, room_id, *, ids=None) -> str:
    hub = (find_room(state, room_id) or {}).get("hub")
    if not hub:
        return ""
    return _hub_paths(state, name, setting_value(state, "project_root", ""), room_id, hub, ids=ids)


def _usage_block(state, call_kind, desk_memory="", room_id=None, *, stage=None, work_root=None):
    if call_kind not in CALL_KINDS:
        raise ValueError(f"알 수 없는 호출 종류입니다: {call_kind}")
    root = setting_value(state, "project_root", "")
    room_id = room_id or active_room_id(state, "")
    hub = (find_room(state, room_id) or {}).get("hub")
    shared = hub_room(state) if not hub and not work_root else None
    shared_record = (render_prompt("2_chat.md", "hub_record", chat_path=f"adk/chat/{shared['id']}/chat.md",
                                   chat_find=chat_find_text(root, shared["id"])) if shared else "")
    plan_format = _PRODUCT_ROOT / 'data' / 'guides' / 'plan-format.md'
    settings = get_settings(state)
    if call_kind == "토의":
        paths = (
            _hub_paths(state, "1_discussion.md", root, room_id, hub) if hub else
            render_prompt("1_discussion.md", "computer", work_root=work_root,
                          chat_path=Path(root) / "adk" / "chat" / room_id / "chat.md")
            if work_root else
            render_prompt("1_discussion.md", "project", project_root=root, room_id=room_id,
                          board_path=plan_board_files.board_relative_for_room(state, room_id) or "(표시 보드 없음)",
                          map_path=project_map.MAP_NAME,
                          map_format=project_map.MAP_FORMAT)
        )
        action = read_section("1_discussion.md", "action")
        if hub or work_root:
            action += read_section("1_discussion.md", "action_hub" if hub else "action_computer")
        if stage == 4:
            action += read_section("1_discussion.md", "recommend")
        return "\n".join(filter(None, [
            render_prompt("1_discussion.md", "main", paths=paths, action=action,
                          chat_find=chat_find_text(root, room_id)),
            shared_record, MARKER_FORMAT_RULE, work_rules_block(settings, "common", "style", "discussion")]))
    lines = [read_section("2_chat.md", "intro"),
             (_hub_paths(state, "2_chat.md", root, room_id, hub) if hub else
              render_prompt("2_chat.md", "computer_paths", value_0=work_root, value_1=f"{Path(root) / 'adk' / 'chat' / room_id / 'chat.md'}")
              if work_root else
              render_prompt("2_chat.md", "project", project_root=root, room_id=room_id,
                            map_path=project_map.MAP_NAME, map_format=project_map.MAP_FORMAT)
              + "\n" + render_prompt("2_chat.md", "map_update",
                  value_0=f"{project_map.MAP_ROW_RULE} {project_map.map_language_rule(settings)}")),
             shared_record]
    if hub or shared:
        branch = hub or shared["hub"]
        lines.append(render_prompt("2_chat.md", "hub_base", value_0=GUIDE_DIR / "hub-branches.md",
                                   value_1=branch["remote"], value_2=branch["base"]))
        if shared:
            lines.append(render_prompt("2_chat.md", "hub_forward", value_1=branch["remote"], value_2=branch["base"]))
    lines.extend([ARTIFACT_PREVIEW_RULE, OUTPUT_FOLDER_RULE])
    test_enabled = is_test_enabled(state)
    if hub:
        action = read_section("2_chat.md", "hub")
    elif work_root:
        action = read_section("2_chat.md", "computer")
    else:
        sections = [
            render_prompt("2_chat.md", "plan", value_0=plan_format, reply_language=reply_language(settings)),
            read_section("2_chat.md", "direct_edit"),
            read_section("2_chat.md", "application"),
            read_section("2_chat.md", "application_submit"),
        ]
        action = " ".join(section.strip() for section in sections if section)
    if call_kind == "대화":
        action += " " + read_section("2_chat.md", "recommend")
    lines.append(action)
    if call_kind == "대화":
        if not hub:
            lines.append(chat_delegation_rule())
            lines.append(read_section("2_chat.md", "difficulty"))
            if not work_root:
                lines.append(render_prompt("2_chat.md", "difficulty_project", **plan_key_values(settings)))
        finder = chat_find_text(root, room_id)
        lines.append(render_prompt("2_chat.md", "computer_search", chat_find=finder) if hub or work_root
                     else render_prompt("2_chat.md", "project_search", chat_find=finder))
    lines.extend([
        f"{PLAIN_REPLY_RULE} {chat_progress_rule(settings)}",
        work_rules_block(settings, "common", "style", "windows", "chat",
                         *(() if hub or work_root else ("chat_edit",)), *(() if hub else ("code",)),
                         *(() if hub or work_root else ("code_map",))),
    ])
    if not hub:
        lines.extend([work_guide(settings, "task_test"), verification_guide(root, "desk"),
                      read_section("3_task.md", "verification_chat")]
                     if test_enabled else [VERIFICATION_OFF_RULE])
    return "\n".join(line for line in lines if line)


def _shared_blocks(data_dir, settings, project_root, has_project):
    try:
        skills_dir = desk_skills.skills_path(data_dir, settings)
    except (OSError, RuntimeError):
        skills_dir = None
    return {"common_rules": desk_rules.rules_block(data_dir, skills_dir, has_project),
            "skills": desk_skills.skills_block(data_dir, settings, project_root)}


async def prepare_shared_blocks(state, data_dir, project_root, *, room_id, work_root=None, discussion=False):
    if discussion:
        return {"common_rules": await asyncio.to_thread(desk_rules.rules_text_block, data_dir)}
    computer = bool(work_root) and not (find_room(state, room_id) or {}).get("hub")
    return await asyncio.to_thread(_shared_blocks, data_dir, dict(get_settings(state)),
                                   "" if computer else project_root, not computer)


async def prepare_memory_guide(request):
    memory_dir = request.get("desk_memory_dir")
    if memory_dir:
        await asyncio.to_thread(frequent_entries, memory_dir)


def _frequent_block(desk_memory):
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        frequent = frequent_entries(desk_memory)
    else:
        frequent = cached_frequent_entries(desk_memory)
    if frequent:
        items = "\n".join(f"- {name}" + (f": {summary}" if summary else "") for name, summary in frequent)
        return render_prompt("2_chat.md", "memory_frequent", value_0=items)
    return ""


def usage_text_and_key(state, *, task=False, request=None, desk_memory="", chat_received=False, **options):
    if task:
        base = _task_usage_block(state, chat_received=chat_received, **options)
    else:
        base = _usage_block(state, "대화", **options)
    frequent = ""
    if desk_memory and not (task and chat_received) and setting_value(state, "desk_memory") is not False:
        guides = _PRODUCT_ROOT / "data" / "guides"
        guide = f"{guides}/desk-memory.md" if task else guides / "desk-memory.md"
        base += "\n" + render_prompt("2_chat.md", "memory", desk_memory=desk_memory, value_1=guide)
        frequent = _frequent_block(desk_memory)
    suffix = _chat_suffix(state, request) if not task else ""
    return base + ("\n" + frequent if frequent else "") + suffix, base + suffix


def _chat_suffix(state, request):
    text = ""
    if request is not None:
        text += "\n" + identity_line(get_settings(state), "2_chat.md", request["agent_id"])
        text += worktree_lines(request)
    return text


def worktree_lines(request):
    room = request.get("worktree")
    if isinstance(room, dict):
        return "\n" + render_prompt("2_chat.md", "worktree_room", project_root=room["project_root"],
                                    work_root=room["worktree"], value_0=room["branch"],
                                    value_1=room["target_root"], value_2=room["target_branch"])
    return "\n" + render_prompt("2_chat.md", "worktree", value_0=WORKTREE_GUIDE) if request.get("worktree_offer") else ""


def _is_autonomous(executor, report_context):
    return (report_context or {}).get("autonomous", (executor or {}).get("choice") == "direct")


def _executor_rules(autonomous):
    if not autonomous:
        return read_section("3_task.md", "executor_separate")
    batch = _PRODUCT_ROOT / "scripts" / "delegate" / "delegate_batch.py"
    return "\n".join([read_section("3_task.md", "executor_direct"),
                      render_prompt("3_task.md", "delegate", value_0=str(_python()), value_1=batch)])


def _task_usage_block(state, *, room_id=None, chat_received=False, executor=None, report_context=None):
    settings = get_settings(state)
    context = report_context or {}
    test_required = context.get("test_required", is_test_enabled(state))
    hub = (find_room(state, room_id or active_room_id(state, "")) or {}).get("hub")
    parts = [read_section("3_task.md", "main")]
    if chat_received:
        parts.append(read_section("3_task.md", "task_priority"))
    else:
        parts[:0] = [read_section("2_chat.md", "intro"),
                     render_prompt("2_chat.md", "project", project_root=settings.get("project_root", ""),
                                   room_id=room_id or active_room_id(state, ""), map_path=project_map.MAP_NAME,
                                   map_format=project_map.MAP_FORMAT),
                     ARTIFACT_PREVIEW_RULE, OUTPUT_FOLDER_RULE]
    parts.extend([_executor_rules(_is_autonomous(executor, context)),
                  "" if context.get("git_absent") else TASK_GIT_RULE,
                  TASK_PROTECTED_RULE, task_outside_files_rule(settings)])
    needs_common = hub or not chat_received
    if is_test_enabled(state):
        parts.append(TASK_ASSERTION_REPORT_RULE)
        parts.extend([TASK_TEST_GUIDE, work_guide(settings, "task_test") if needs_common else ""])
    elif needs_common:
        parts.append(VERIFICATION_OFF_RULE)
    parts.append(work_rules_block(settings, "task", *(() if chat_received else ("code", "code_map"))))
    progress = read_section("3_task.md", "progress_report") if chat_received else progress_rule(settings)
    parts.append(report_line(test_required, settings=settings, git=not context.get("git_absent")))
    if needs_common:
        parts.extend([render_prompt("3_task.md", "background", value_0=COMMAND_CHECK_SECONDS), program_rule()])
    parts.extend([progress, REPORT_RULES, CHECKS_RULE if test_required else "",
                  GIT_ABSENT_FILES_RULE if context.get("git_absent") else ""])
    if not chat_received:
        parts.append(work_rules_block(settings))
    return "\n".join(filter(None, parts))


def step_usage_set(*, start="", resume="", include_start=True,
                   state=None, plan_path=None, step=None, task_id=None, room_id=None, wave=False, direct=False):
    if include_start and plan_path:
        verification = ""
        if state is not None and is_test_enabled(state):
            verification = (render_prompt("3_task.md", "verification_task", value_0=task_id or "desk") if direct else
                            verification_guide(setting_value(state, "project_root", ""), task_id or "desk"))
        start = "\n".join(filter(None, [render_prompt("4_step.md", "call_wave" if wave else "call",
                                                     plan_path=plan_path, step=step,
                                                     board_path=plan_board_files.ai_relative(plan_path)),
                                       verification, start]))
    return "\n".join(filter(None, [render_prompt("4_step.md", "start", step_start=start) if include_start and start else "",
                                   render_prompt("4_step.md", "resume", step_resume=resume) if resume else ""]))


def task_step_rules(executor, report_context):
    autonomous = _is_autonomous(executor, report_context)
    lines = [render_prompt("4_step.md", "report_context", value_0="예 (보드 갱신 안 함)" if report_context.get("last_step") else "아니오")]
    if autonomous:
        lines.append(read_section("4_step.md", "direct_last" if report_context.get("last_step") else "direct_middle"))
    excluded = {"세션권고"} if not (autonomous and report_context.get("last_step")) else set()
    if not report_context.get("test_required"):
        excluded.add("검사")
    if report_context.get("git_absent"):
        excluded.update({"스테이징", "커밋"})
    lines.append(marker_list_line("task_report", excluded))
    return "\n".join(lines)


def _plan_status(state, proposal, task, get_stop):
    if task:
        step = task.get("target_step")
        return (render_prompt("2_chat.md", "state_plan_step", value_0=step) if step
                else read_section("2_chat.md", "state_plan_running"))
    kind = get_stop(state, proposal)
    section = "question" if kind == "question" else "stopped" if kind else "waiting"
    return read_section("2_chat.md", f"state_plan_{section}")


def open_plan_lines(state, room_id, *, proposals=None, running_tasks=None, get_stop=stopped_kind):
    plans = {}
    items = all_proposals(state) if proposals is None else proposals
    for proposal in items:
        path = proposal.get("plan_path")
        if (path and proposal.get("approval_id") and proposal.get("status") != "superseded"
                and not plan_lifecycle.plan_closed(proposal)):
            plans.pop(path, None)
            plans[path] = proposal
    if not plans:
        return ""
    tasks = {}
    running = _running_tasks(state) if running_tasks is None else running_tasks
    for task in running:
        tasks.setdefault(task.get("proposal_id"), task)
    return "\n".join(
        render_prompt("2_chat.md", "state_plan", value_0=path,
                      value_1=_plan_status(state, proposal, tasks.get(proposal["id"]), get_stop),
                      value_2=read_section("2_chat.md", "state_plan_this_room"
                                           if proposal.get("room_id") == room_id else "state_plan_other_room"))
        for path, proposal in plans.items())


def _waiting_question_line(state, room_id, *, proposals=None) -> str:
    items = all_proposals(state) if proposals is None else proposals
    if any(p.get("room_id") == room_id and waiting_question(p) for p in items):
        return read_section("5_relay.md", "state_question")
    return ""


def chat_state_line(state, request, *, include_applicant=False):
    if request.get("work_root"):
        return ("", "") if include_applicant else ""
    room_id = request.get("room_id")
    proposals = all_proposals(state)
    running_tasks = list(_running_tasks(state))

    stops = {}

    def get_stop(state, proposal):
        key = proposal["id"]
        if key not in stops:
            stops[key] = stopped_kind(state, proposal)
        return stops[key]

    @cache
    def get_waiting():
        return waiting_step(state, room_id)

    target = _applicant_target(state, room_id, get_waiting=get_waiting,
                               proposals=proposals, running_tasks=running_tasks, get_stop=get_stop)
    applicant = is_applicant_call(state, target, request)
    question = _waiting_question_line(state, room_id, proposals=proposals) if applicant else ""
    implementation = implementation_state_line(
        state, room_id, call="chat", request=request, get_waiting=get_waiting,
        proposals=proposals, running_tasks=running_tasks, get_stop=get_stop)
    line = "\n".join(filter(None, [
        implementation, question,
        open_plan_lines(state, room_id, proposals=proposals, running_tasks=running_tasks, get_stop=get_stop)]))
    if include_applicant:
        guide = applicant_usage_set(settings=get_settings(state)) if applicant else ""
        return guide, line
    return line


def relay_state_line(state, room_id, *, work_root=None):
    if work_root:
        return ""
    return "\n".join(filter(None, [implementation_state_line(state, room_id, call="relay"),
                                   _waiting_question_line(state, room_id)]))


def stage_chat_set(state, room_id, *, work_root=None):
    board = "" if work_root else plan_board_files.board_relative_for_room(state, room_id)
    return render_prompt("5_relay.md", "state_board", board_path=board) if board else ""


def _applicant_target(state, room_id, *, get_waiting=None, proposals=None, running_tasks=None, get_stop=stopped_kind):
    task = (next((t for t in running_tasks if t.get("room_id") == room_id), None)
            if running_tasks is not None else running_task(state, room_id))
    target = task or plan_board_files.active_proposal(state, room_id)
    if target:
        return target
    waiting = get_waiting() if get_waiting else waiting_step(state, room_id)
    if waiting:
        return waiting[0]
    items = all_proposals(state) if proposals is None else proposals
    return next((p for p in reversed(items) if p.get("room_id") == room_id
                 and get_stop(state, p)), None)


def is_consultation(state, request, *, get_waiting=None):
    if request.get("work_root"):
        return False
    target = _applicant_target(state, request.get("room_id"), get_waiting=get_waiting)
    return bool(target and not is_applicant_call(state, target, request))


def applicant_for_call(state, room_id, *, request=None, work_root=None, required=False, get_waiting=None):
    if work_root or (request or {}).get("work_root"):
        return ""
    if required or is_applicant_call(state, _applicant_target(state, room_id, get_waiting=get_waiting), request):
        return applicant_usage_set(settings=get_settings(state))
    return ""


def marker_format_block():
    return {"key": MARKER_FORMAT_RULE}


def marker_format_set(record=None):
    from .session_resume import block_key
    sent = (record or {}).get("blocks", {}).get("marker_format") == block_key(MARKER_FORMAT_RULE)
    return "" if sent else MARKER_FORMAT_RULE


def wrap_session_rules(sets, names):
    present = [name for name in names if sets.get(name)]
    if not present:
        return
    sets[present[0]] = "<session_rules>\n" + sets[present[0]]
    sets[present[-1]] += "\n</session_rules>"


def select_usage_sets(*, chat="", structure="", applicant="", task="", record=None, implementing=False, direct=False,
                      step_start="", step_identity=None, resume="",
                      stage_state="", stage_data="", state_line="", chat_key=None, task_key=None, shared_blocks=None):
    from .session_resume import block_key
    blocks = (record or {}).get("blocks", {})
    selected = {}
    if (not implementing or direct) and blocks.get("chat_guide") != block_key(chat if chat_key is None else chat_key) and chat:
        selected["chat"] = chat
    if (not implementing or direct) and structure and (
            "chat" in selected or blocks.get("structure") != block_key(structure)):
        selected["structure"] = structure
    task_due = implementing and bool(task) and blocks.get("task_guide") != block_key(task if task_key is None else task_key)
    resend = "chat" in selected if not implementing or direct else task_due
    for name in ("common_rules", "skills"):
        text = (shared_blocks or {}).get(name)
        if text and (resend or blocks.get(name) != block_key(text)):
            selected[name] = text
    if (not implementing or direct) and applicant and blocks.get("applicant_guide") != block_key(applicant):
        selected["applicant"] = applicant
    stage = "\n".join(filter(None, [state_line, stage_state if "applicant" in selected else "", stage_data]))
    if stage:
        selected["stage_chat"] = stage
    if task_due:
        selected["task"] = task
    if implementing and step_start and (not step_identity or blocks.get("step_start") != block_key(step_identity)):
        selected["step_start"] = step_start
    if implementing and resume:
        selected["step_resume"] = resume
    carrier = next((name for name in ("chat", "task") if name in selected), None)
    if carrier and (format_rule := marker_format_set(record)):
        selected[carrier] += "\n" + format_rule
    if implementing and not direct:
        wrap_session_rules(selected, ("task", "common_rules", "skills"))
    else:
        wrap_session_rules(selected, ("chat", "structure", "common_rules", "skills", "applicant"))
        wrap_session_rules(selected, ("task",))
    return selected


def chat_usage_sets(state, chat_request, structure, options, *, record=None, shared_blocks=None):
    guide, chat_key = usage_text_and_key(state, **options)
    root = chat_request.get("work_root")
    applicant, line = chat_state_line(state, chat_request, include_applicant=True)
    status = stage_chat_set(state, chat_request.get("room_id"), work_root=root) if applicant else ""
    return select_usage_sets(chat=guide, chat_key=chat_key, structure=structure if not root else "",
                             applicant=applicant, record=record, shared_blocks=shared_blocks,
                             stage_state=status, state_line=line)


def desk_usage_block(state, call_kind, *args, **options):
    if call_kind != "대화":
        return _usage_block(state, call_kind, *args, **options)
    if args:
        options["desk_memory"] = args[0]
    structure = options.pop("structure_block", None)
    room_id = options.get("room_id") or active_room_id(state, "")
    request = dict(options.get("request") or {}, room_id=room_id, work_root=options.get("work_root"))
    selected = chat_usage_sets(state, request, structure, options)
    return "\n".join(selected.values())
