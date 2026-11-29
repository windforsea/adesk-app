def is_line(value):
    return isinstance(value, str) and bool(value) and value == value.strip() and len(value.splitlines()) == 1


def _line(value, name, limit):
    if not is_line(value) or len(value) > limit:
        raise ValueError(f"QA {name}은 비어 있지 않은 {limit}자 이하 한 줄이어야 합니다.")


def validate_report(items):
    if not isinstance(items, list):
        raise ValueError("qa는 area·steps 객체 목록이어야 합니다.")
    areas = set()
    for item in items:
        if not isinstance(item, dict) or not {"area", "steps"} <= set(item):
            raise ValueError("QA 항목에는 area·steps가 필요합니다.")
        _line(item["area"], "area", 120)
        if not isinstance(item["steps"], list) or not item["steps"]:
            raise ValueError("QA steps는 비어 있지 않은 확인 단계 목록이어야 합니다.")
        for step in item["steps"]:
            _line(step, "steps", 200)
        if item["area"] in areas:
            raise ValueError("같은 QA area의 확인 단계는 한 항목으로 묶으세요.")
        areas.add(item["area"])
    return items
