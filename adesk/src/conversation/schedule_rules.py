from datetime import datetime
import re


MIN_DELAY_SECONDS = 3
MAX_DELAY_SECONDS = 2592000
MAX_ROOM_SCHEDULES = 20
AUTO_CHAIN_LIMIT = 5


def parse_schedule_marker(value, *, now, active_proposal_id=None, work_root=None):
    header, _, prompt = value.strip().partition("\n")
    prompt = prompt.strip()
    if not prompt:
        raise ValueError("[예약호출] 둘째 줄부터 할 일을 쓰세요.")
    key, _, target = header.partition(":")
    target = target.strip()
    if key == "시점" and target == "계획완료":
        if work_root or not active_proposal_id:
            raise ValueError("[예약호출] 계획완료는 진행 중인 계획이 있는 프로젝트 방에서만 쓸 수 있습니다.")
        return dict(trigger="plan_complete", run_at=None, proposal_id=active_proposal_id, prompt=prompt)
    if key == "초" and re.fullmatch(r"[0-9]+", target):
        digits = target.lstrip("0") or "0"
        if len(digits) > len(str(MAX_DELAY_SECONDS)):
            raise ValueError("[예약호출] 30일 이내로 지정하세요.")
        run_at = now + int(digits)
    elif key == "시각" and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}(:[0-9]{2})?", target):
        try:
            local = datetime.fromisoformat(target)
            run_at = local.timestamp()
            if datetime.fromtimestamp(run_at) != local:
                raise ValueError
        except (ValueError, OSError, OverflowError):
            raise ValueError("[예약호출] 유효한 PC 로컬 시각을 쓰세요.") from None
    else:
        raise ValueError("[예약호출] 첫 줄에 초: 정수, 시각: YYYY-MM-DD HH:MM[:SS], 시점: 계획완료 중 하나를 쓰세요.")
    if not now + MIN_DELAY_SECONDS <= run_at <= now + MAX_DELAY_SECONDS:
        raise ValueError("[예약호출] 3초 이상 30일 이내로 지정하세요.")
    return dict(trigger="time", run_at=run_at, proposal_id=None, prompt=prompt)


def make_scheduled_call(schedule, *, schedule_id, agent_id, model, effort, now, source_message_id, chain_count):
    return dict(schedule, id=schedule_id, agent_id=agent_id, model=model, effort=effort,
                created_at=now, source_message_id=source_message_id, chain_count=chain_count)


def _timestamp(value):
    if type(value) not in (int, float):
        return False
    try:
        datetime.fromtimestamp(value)
    except (ValueError, OSError, OverflowError):
        return False
    return True


def valid_scheduled_calls(calls):
    if not isinstance(calls, list) or len(calls) > MAX_ROOM_SCHEDULES:
        return False
    ids = set()
    for item in calls:
        if not isinstance(item, dict) or any(not isinstance(item.get(k), str) or not item[k].strip()
                                            for k in ("id", "agent_id", "prompt", "source_message_id")):
            return False
        if item["id"] in ids or any(k not in item or item[k] is not None and not isinstance(item[k], str)
                                   for k in ("model", "effort")):
            return False
        ids.add(item["id"])
        if not _timestamp(item.get("created_at")) or type(item.get("chain_count")) is not int:
            return False
        if not 0 <= item["chain_count"] <= AUTO_CHAIN_LIMIT:
            return False
        if "run_at" not in item or "proposal_id" not in item:
            return False
        proposal = item["proposal_id"]
        if item.get("trigger") == "time":
            if not _timestamp(item["run_at"]) or proposal is not None:
                return False
        elif item.get("trigger") == "plan_complete":
            if item["run_at"] is not None or not isinstance(proposal, str) or not proposal.strip():
                return False
        else:
            return False
    return True


def add_scheduled_call(calls, item):
    result = [*calls, item]
    if not valid_scheduled_calls(result):
        raise ValueError("scheduled_calls")
    return result


def cancel_scheduled_call(calls, schedule_id):
    return [item for item in calls if item["id"] != schedule_id]


def split_missed(calls, now):
    pending, missed = [], []
    for item in calls:
        expired = item["trigger"] == "time" and item["run_at"] < now
        (missed if expired else pending).append(item)
    return pending, missed


def activate_plan_schedules(calls, proposal_id, now):
    return [dict(item, trigger="time", run_at=now + MIN_DELAY_SECONDS, proposal_id=None)
            if item["trigger"] == "plan_complete" and item["proposal_id"] == proposal_id else item
            for item in calls]


def drop_plan_schedules(calls, proposal_id):
    return [item for item in calls if item["trigger"] != "plan_complete" or item["proposal_id"] != proposal_id]


def pending_schedules_line(calls):
    parts = []
    for item in calls:
        when = ("계획완료" if item["trigger"] == "plan_complete"
                else datetime.fromtimestamp(item["run_at"]).isoformat(" ", timespec="seconds"))
        summary = " ".join(item["prompt"].split())[:80]
        parts.append(f"{item['id']} ({when}) {summary}")
    return "대기 예약: " + " · ".join(parts) if parts else ""
