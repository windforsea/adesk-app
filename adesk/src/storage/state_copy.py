from __future__ import annotations

from copy import deepcopy

_STATE_SCALARS = frozenset((str, int, bool, float, type(None)))
_TEXT_KEY = frozenset((str,))


def _copy_snapshot(value, memo):
    value_type = type(value)
    if value_type in _STATE_SCALARS:
        return value
    key = id(value)
    if key in memo:
        return memo[key]
    if value_type is dict and _TEXT_KEY.issuperset(map(type, value)):
        result = memo[key] = value.copy()
        for field, item in value.items():
            if type(item) not in _STATE_SCALARS:
                result[field] = _copy_snapshot(item, memo)
        return result
    if value_type is list:
        result = memo[key] = value.copy()
        for index, item in enumerate(result):
            if type(item) not in _STATE_SCALARS:
                result[index] = _copy_snapshot(item, memo)
        return result
    return deepcopy(value, memo)


def copy_state(state):
    return _copy_snapshot(state, {})
