from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ..project import project_map
from ..project.rooms_state import find_room, hub_room
from ..storage.store_settings import get_settings, is_test_enabled
from . import desk_guide as guide
from . import prompt_items as items
from .applicant_guide import applicant_sections
from .prompt_files import read_section, render_prompt
from .work_rules import delegation_guide_enabled, work_guide, work_rules_block

CHAT = frozenset({"chat", "review"})
RELAYS = frozenset({"completion_relay", "question_relay", "rejected_relay"})
TASK = frozenset({"direct", "separate"})
BASE = CHAT | RELAYS | {"user_accept_relay", "plan_queue_check", "direct"}
ALL = BASE | TASK
PER_CALL_MARKERS = frozenset({"대화방제목", "계획점검"})


@dataclass(frozen=True)
class Piece:
    name: str
    title: str
    body: str
    calls: frozenset[str]
    enabled: bool = True
    needs: tuple[str, ...] = ()
    markers: tuple[str, ...] = ()
    persistent: bool = True
    hash_text: str | None = None

    @property
    def key(self):
        return self.body if self.hash_text is None else self.hash_text


def _lines(*parts):
    return "\n".join(filter(None, parts))


def _chat(section, **values):
    return render_prompt("2_chat.md", section, **values)


def _task(section):
    return read_section("3_task.md", section)


def _paths(state, root, request, hub):
    room = request["room_id"]
    if hub:
        return guide.hub_paths_line(state, "2_chat.md", room)
    if work := request.get("work_root"):
        return _chat("computer_paths", value_0=work, value_1=Path(root) / "adk" / "chat" / room / "chat.md")
    return _chat("project", project_root=root, room_id=room, map_path=project_map.MAP_NAME,
                 map_format=project_map.MAP_FORMAT)


def _hub_rules(root, hub, shared):
    if not hub and not shared:
        return ""
    branch = hub or shared["hub"]
    values = dict(value_1=branch["remote"], value_2=branch["base"])
    base = _chat("hub_base", value_0=items.GUIDE_DIR / "hub-branches.md", **values)
    if hub:
        return base
    room = shared["id"]
    return _lines(_chat("hub_record", chat_path=f"adk/chat/{room}/chat.md",
                        chat_find=guide.chat_find_text(root, room)), base, _chat("hub_forward", **values))


def guide_pieces(state, request, *, shared_blocks=None, structure="", frequent="", applicant=False,
                 question=False, rejected=False, commit_only=False, wave=False, executor=None):
    settings = get_settings(state)
    root = settings.get("project_root", "")
    room = request["room_id"]
    current = find_room(state, room) or {}
    hub = current.get("hub")
    project = not hub and not request.get("work_root")
    shared = hub_room(state) if project else None
    work = delegation_guide_enabled(settings)
    tests = is_test_enabled(state)
    memory = request.get("desk_memory_dir") if settings.get("desk_memory") is not False else None
    blocks = shared_blocks or {}
    tree = request.get("worktree")
    offer = project and not tree and request.get("worktree_offer")
    pieces = []

    def add(name, title, body, calls=BASE, enabled=True, *, needs=(), markers=(), persistent=True, key=None):
        if markers:
            needs = (*needs, "base_markers")
        pieces.append(Piece(name, title, body, calls, bool(enabled), needs, markers, persistent, key))

    add("base_project", "작업 위치", _lines(_chat("intro"), _paths(state, root, request, hub)), ALL)
    add("base_identity", "역할과 답변", _lines(guide.identity_line(settings, "2_chat.md", request["agent_id"]),
                                         guide.PLAIN_REPLY_RULE))
    add("base_progress", "진행 알림", guide.chat_progress_rule(settings), ALL)
    add("base_markers", "표시 형식", guide.MARKER_FORMAT_RULE, ALL)
    add("work_base", "공통 작업 지침", work_rules_block(settings), ALL, work)
    add("chat_work", "대화 작업 지침", work_rules_block(settings, "style", "chat"), BASE, work)
    add("base_files", "문서와 생성물", _lines(items.ARTIFACT_PREVIEW_RULE, items.OUTPUT_FOLDER_RULE), ALL)
    add("base_search", "기록 찾기", _chat("project_search" if project else "computer_search",
                                      chat_find=guide.chat_find_text(root, room)))
    add("base_shell", "셸 명령과 상주 프로그램", guide.shell_rule(), BASE, not hub)
    add("base_map", "맵 갱신", _chat("map_update", value_0=f"{project_map.MAP_ROW_RULE} "
                                f"{project_map.map_language_rule(settings)}"), BASE, project)
    add("base_plan", "계획서 위치와 양식", _chat("plan", value_0=items.GUIDE_DIR / "plan-format.md",
                                         reply_language=guide.reply_language(settings)), BASE, project)
    add("base_recommend", "새 세션 권고", _chat("recommend"), markers=("세션권고",))
    add("chat_schedule", "예약 호출", _chat("schedule", value_0=guide.SCHEDULE_GUIDE), CHAT, not hub,
        markers=("예약호출",))
    add("chat_schedule_cancel", "예약 취소", _chat("schedule_cancel"), CHAT, not hub and current.get("scheduled_calls"),
        markers=("예약취소",))
    add("relay_schedule", "완료 중계 예약", render_prompt("6_applicant.md", "schedule_relay", value_0=guide.SCHEDULE_GUIDE),
        frozenset({"completion_relay"}), not hub, markers=("예약호출",))
    add("base_memory", "메모리 사용", _chat("memory", desk_memory=memory, value_1=items.GUIDE_DIR / "desk-memory.md"),
        ALL, memory)
    add("base_memory_frequent", "자주 겪은 문제", frequent, ALL, memory, key=memory)
    add("base_worktree_room", "워크트리 전용 방", guide.worktree_lines(request).strip() if tree else "", BASE, tree)
    add("common_rules", "공통 규칙", blocks.get("common_rules", ""), ALL)
    add("skills", "스킬 목록", blocks.get("skills", ""), ALL)
    add("structure", "프로젝트 구조", structure, BASE, project,
        key=project_map.index_hash_text(structure or ""))

    add("chat_plan", "계획 신청과 직접 수정",
        _lines(_chat("direct_edit"), _chat("application"), _chat("application_submit"),
               _chat("application_step"), work_guide(settings, "chat_edit")), CHAT, project,
        needs=("base_plan", "chat_difficulty", "chat_delegation"), markers=("신청", "작업할단계"))
    add("chat_delegation", "대화 위임", _chat("delegation", value_0=guide.DELEGATION_GUIDE), CHAT, not hub,
        needs=("chat_difficulty", "base_shell"), markers=("위임", "위임중지"))
    add("chat_difficulty", "난이도 선택", _chat("difficulty", value_0=guide.DELEGATION_GUIDE), CHAT, not hub)
    add("chat_worktree", "워크트리 요청", guide.worktree_lines(request).strip() if offer else "", CHAT, offer,
        markers=("워크트리",))
    add("chat_hub", "공용 방 사용", _hub_rules(root, hub, shared), CHAT, hub or shared, markers=("허브전송",))
    add("chat_registration", "규칙과 스킬 등록", blocks.get("registration", ""), CHAT)
    add("chat_code", "코드 수정", _lines(work_guide(settings, "code"),
        work_guide(settings, "code_map") if project else ""), CHAT | TASK, work and not hub)
    add("test_guide", "테스트 작성", work_guide(settings, "task_test"), CHAT | TASK, work and not hub and tests)
    add("verification_cmd", "검증기 명령", guide.verification_guide(root, "desk"), CHAT | {"direct"}, not hub and tests)
    add("chat_verification", "대화 검증", _task("verification_chat"), CHAT, not hub and tests)
    add("test_off", "테스트 끔", guide.VERIFICATION_OFF_RULE, CHAT | TASK, not hub and not tests)
    add("chat_place", "방별 작업 범위", _chat("hub" if hub else "computer"), CHAT, not project)

    _plan_pieces(add, settings, applicant, question, rejected, commit_only, wave)
    _task_pieces(add, settings, tests, executor, request.get("report_context") or {}, hub=bool(hub))
    return pieces


def _plan_pieces(add, settings, applicant, question, rejected, commit_only, wave):
    def event(name, title, calls, *sections, enabled=True, needs=(), markers=()):
        add(name, title, applicant_sections(settings, *sections), frozenset(calls), enabled,
            needs=needs, markers=markers, persistent=False)

    control = RELAYS | {"review"}
    if applicant:
        control |= {"chat"}
    sources = ("relay_sources", "plan_control")
    event("plan_control", "신청한 계획의 진행과 재개", control, "main", "control", "state", "board",
          markers=("재개", "구현지시", "구현중지", "계획종료", "단계수락", "작업할단계"))
    event("relay_sources", "중계 자료와 스테이징", RELAYS, "sources", "staging", markers=("스테이징",))
    event("relay_completion", "완료 중계", {"completion_relay"}, "completion", "plan_summary",
          needs=(*sources, "base_recommend"), markers=("단계수락", "커밋"))
    event("relay_rejected", "반려 중계", {"rejected_relay"}, "rejected", enabled=not commit_only,
          needs=("relay_rejection",))
    event("relay_commit", "커밋 반려 중계", {"rejected_relay"}, "commit", enabled=commit_only,
          needs=("relay_rejection",))
    event("relay_rejection", "반려와 커밋 반려 처리", {"rejected_relay", "chat"} if applicant and rejected
          else {"rejected_relay"}, "rejection", "no_finish", needs=sources)
    event("relay_question", "질문 대기 처리", {"question_relay", "chat"} if applicant and question
          else {"question_relay"}, "question", "no_finish", needs=sources)
    event("relay_wave", "함께 실행한 단계의 중계", RELAYS, "wave", enabled=wave, needs=sources)
    event("relay_user_accept", "사용자 수락 중계", {"user_accept_relay"}, "user_accept", "plan_summary",
          needs=("base_map",))


def _task_pieces(add, settings, tests, executor, context, *, hub=False):
    git = not context.get("git_absent")
    checks = context.get("test_required", tests)
    add("task_main", "구현 범위와 보호 경로", _lines(_task("main"), items.TASK_PROTECTED_RULE,
        items.task_outside_files_rule(settings), work_guide(settings, "task")), TASK)
    add("task_priority", "직접 구현 우선순위", _task("task_priority"), frozenset({"direct"}), persistent=False)
    add("task_executor", "구현 실행 방식", guide.executor_rules(executor, context), TASK)
    add("task_git", "구현 변경 관리", items.TASK_GIT_RULE if git else guide.GIT_ABSENT_FILES_RULE, TASK,
        markers=("스테이징",) if git else ())
    add("task_test", "구현 테스트", _lines(items.TASK_ASSERTION_REPORT_RULE, items.TASK_TEST_GUIDE), TASK, tests)
    add("task_report", "구현 결과 보고", _lines(guide.report_line(checks, settings=settings, git=git),
        guide.REPORT_RULES, guide.CHECKS_RULE if checks else "", _task("progress_report")), TASK,
        markers=("커밋",) if git else ())
    add("task_background", "별도 구현의 셸 명령", _lines(render_prompt("3_task.md", "background",
        value_0=guide.COMMAND_CHECK_SECONDS), guide.program_rule()),
        TASK if hub else frozenset({"separate"}), persistent=False)
