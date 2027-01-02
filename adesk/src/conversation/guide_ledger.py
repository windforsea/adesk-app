from __future__ import annotations

from dataclasses import dataclass

from ..message_rules import MARKER_RULES
from .desk_guide import applicant_conditions, frequent_block, stage_chat_set
from .guide_pieces import PER_CALL_MARKERS, TASK, guide_pieces
from .session_resume import block_key


@dataclass(frozen=True)
class Selection:
    text: str
    cancellations: tuple[str, ...]
    blocks: dict

    @property
    def rules(self):
        body = "\n".join(filter(None, (self.text, *self.cancellations)))
        return f"<session_rules>\n{body}\n</session_rules>" if body else ""

    def chat_header(self, state, request):
        board = stage_chat_set(state, request["room_id"]) if "piece.plan_control" in self.blocks else ""
        return "\n".join(filter(None, (self.rules, board)))


def select_call(state, request, kind, excluded=(), *, record=None, shared_blocks=None, structure="",
                commit_only=False, wave=False, executor=None):
    memory = request.get("desk_memory_dir")
    conditions = applicant_conditions(state, request) if kind == "chat" else {}
    pieces = guide_pieces(state, request, structure=structure or "", shared_blocks=shared_blocks,
                          frequent=frequent_block(memory) if memory else "", **conditions,
                          commit_only=commit_only, wave=wave, executor=executor)
    if kind in TASK:
        markers = MARKER_RULES["task_report"].keys() - set(excluded) - {"세션권고"}
    else:
        markers = MARKER_RULES[kind].keys() - set(excluded)
    return select_pieces(pieces, kind, markers, record)


def _required(pieces, kind, markers, previous):
    active = {piece.name: piece for piece in pieces if piece.enabled and piece.body}
    required = {name for name, piece in active.items() if kind in piece.calls}
    missing = set(markers) - PER_CALL_MARKERS
    for name, piece in active.items():
        if name in required or previous.get("piece." + name):
            missing.difference_update(piece.markers)
    for name, piece in active.items():
        if missing.intersection(piece.markers):
            required.add(name)
            missing.difference_update(piece.markers)

    pending = list(required)
    while pending:
        piece = active[pending.pop()]
        for name in piece.needs:
            if name in active and name not in required:
                required.add(name)
                pending.append(name)
    return required


def select_pieces(pieces, kind, markers=(), record=None):
    previous = (record or {}).get("blocks", {})
    required = _required(pieces, kind, markers, previous)
    lines, cancellations, blocks = [], [], {}
    for piece in pieces:
        name = "piece." + piece.name
        old = previous.get(name)
        if not piece.enabled and piece.persistent and old:
            cancellations.append(f"「{piece.title}」 안내는 이제 적용하지 않는다")
            blocks[name] = {"key": None}
        if piece.name not in required or old == block_key(piece.key):
            continue
        lines.append(f"[안내: {piece.title}]")
        if old:
            lines.append("앞서 받은 같은 제목의 안내를 대신한다")
        lines.append(piece.body)
        blocks[name] = {"key": piece.key}
    if lines and record is not None and not any(k.startswith("piece.") and v for k, v in previous.items()):
        lines.insert(0, "아래 안내가 앞서 받은 세션 안내를 모두 대신한다")
    return Selection("\n".join(lines), tuple(cancellations), blocks)
