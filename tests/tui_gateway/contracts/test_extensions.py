"""``extensions``: the one bounded, namespaced area plugins put facts in on a session snapshot ``info``.

Core owns only the container (``tui_gateway/contracts/extensions.py``); a plugin owns the meaning of its own key.
Unknown top-level fields stay forbidden, so a core typo is still caught.
"""

import json

import pytest

from tui_gateway.contracts import registry
from tui_gateway.contracts.canonical import SessionInventoryFields
from tui_gateway.contracts.canonical_sessions import CanonicalSnapshot, CanonicalSnapshotInfo
from tui_gateway.contracts.extensions import (
    MAX_DEPTH, MAX_FIELDS_PER_PLUGIN, MAX_PLUGINS, MAX_SERIALIZED_BYTES, MAX_STRING_CHARS, extensions_problem,
)

PROTOCOL = "hermes-gateway-v1"


def _reply(info: dict) -> dict:
    """The smallest ``session.create`` / ``session.resume`` result: every required field, a given ``info``."""
    return {
        "session_id": "s1", "stored_session_id": "s1", "messages": [], "message_count": 0, "running": False,
        "authority_epoch": 1, "replay_epoch": "e1", "last_sequence": 0, "subscription_id": "sub", "revision": 1,
        "execution_generation": 1, "pending": [], "prompts": [], "info": info,
    }


@pytest.fixture
def strict(monkeypatch):
    """STRICT is read when the module loads (``HERMES_TEST_ISOLATION``); force it on for one test."""
    monkeypatch.setattr(registry, "STRICT", True)


def _check_create(info: dict) -> None:
    registry.check_result(registry.CANONICAL_METHODS["session.create"], _reply(info))


def test_a_plugin_fact_in_extensions_passes_a_strict_reply(strict):
    _check_create({"desktop_protocol": PROTOCOL, "extensions": {"lane-mirror": {"asking_off": False}}})


def test_a_plugin_fact_in_extensions_passes_session_resume_too(strict):
    reply = _reply({"desktop_protocol": PROTOCOL, "extensions": {"lane-mirror": {"asking_off": True}}})
    registry.check_result(registry.CANONICAL_METHODS["session.resume"], reply)


def test_an_unknown_top_level_info_field_is_still_rejected_in_strict(strict):
    with pytest.raises(registry.ContractViolation, match="asking_off"):
        _check_create({"desktop_protocol": PROTOCOL, "asking_off": False})


def test_an_unknown_top_level_info_field_is_logged_when_not_strict(monkeypatch, caplog):
    monkeypatch.setattr(registry, "STRICT", False)
    _check_create({"desktop_protocol": PROTOCOL, "asking_off": False})
    assert "violates its wire contract" in caplog.text and "asking_off" in caplog.text


def test_the_field_is_declared_once_on_the_shared_inventory_base():
    assert "extensions" in SessionInventoryFields.model_fields
    assert "extensions" in CanonicalSnapshotInfo.model_fields


def test_absent_extensions_leaves_the_reply_as_it_was():
    info = {"desktop_protocol": PROTOCOL}
    parsed = CanonicalSnapshot.model_validate(_reply(info)).info
    assert parsed.extensions is None
    assert parsed.model_dump(exclude_unset=True) == info


def _fields(n: int) -> dict:
    return {f"f{i}": i for i in range(n)}


def _nest(depth: int):
    """``depth`` dict containers, one inside the next, ending in a scalar."""
    return 1 if depth == 0 else {"n": _nest(depth - 1)}


@pytest.mark.parametrize("value", [
    {"lane-mirror": {}},
    {"lane-mirror": {"asking_off": False, "n": 3, "ratio": 0.5, "name": "x", "gone": None, "ids": [1, 2]}},
    {f"p{i}": {"a": 1} for i in range(MAX_PLUGINS)},
    {"lane-mirror": _fields(MAX_FIELDS_PER_PLUGIN)},
    {"lane-mirror": {"s": "x" * MAX_STRING_CHARS}},
    {"lane-mirror": {"deep": _nest(MAX_DEPTH)}},
])
def test_values_inside_the_bounds_are_accepted(value):
    assert extensions_problem(value) is None
    SessionInventoryFields.model_validate({"extensions": value})


@pytest.mark.parametrize("value, needle", [
    ({f"p{i}": {"a": 1} for i in range(MAX_PLUGINS + 1)}, "at most 8 plugins"),
    ({"lane-mirror": _fields(MAX_FIELDS_PER_PLUGIN + 1)}, "at most 16 fields"),
    ({"lane-mirror": {"deep": _nest(MAX_DEPTH + 1)}}, "deeper than 3"),
    ({"lane-mirror": {"s": "x" * (MAX_STRING_CHARS + 1)}}, "longer than 256"),
    ({"lane-mirror": {"ids": list(range(17))}}, "more than 16 items"),
    ({"Lane": {"a": 1}}, "plugin key"),
    ({"1lane": {"a": 1}}, "plugin key"),
    ({"lane-mirror": {"Asking": 1}}, "field name"),
    ({"lane-mirror": {"asking-off": 1}}, "field name"),
    ({"lane-mirror": {"a" * 33: 1}}, "field name"),
    ({"lane-mirror": {"f": float("nan")}}, "finite"),
    ({"lane-mirror": {"f": float("inf")}}, "finite"),
    ({"lane-mirror": {"f": object()}}, "plain JSON"),
    ({"lane-mirror": {"f": (1, 2)}}, "plain JSON"),
    ({"lane-mirror": {"f": {1, 2}}}, "plain JSON"),
    ({"lane-mirror": {"f": b"x"}}, "plain JSON"),
    ({"lane-mirror": "not a dict"}, "must be an object"),
    ({"lane-mirror": {"f": {1: 2}}}, "field name"),
    # 8 plugins x 5 fields x 256 chars passes every per-count bound but is about 10 KiB in total.
    ({f"p{i}": {f"f{j}": "y" * MAX_STRING_CHARS for j in range(5)} for i in range(8)}, "4096 bytes"),
])
def test_each_bound_violation_is_refused_with_a_clear_error(value, needle):
    problem = extensions_problem(value)
    assert problem is not None and needle in problem, problem
    with pytest.raises(ValueError, match=needle):
        SessionInventoryFields.model_validate({"extensions": value})


def test_a_violating_extensions_fails_a_strict_reply(strict):
    with pytest.raises(registry.ContractViolation, match="at most 16 fields"):
        _check_create({"desktop_protocol": PROTOCOL, "extensions": {"p": _fields(17)}})


def test_the_total_limit_counts_serialized_bytes_not_characters():
    wide = {"p": {"a": "é" * 200}}  # 200 chars, 400 UTF-8 bytes: inside every other bound
    assert extensions_problem(wide) is None
    heavy = {f"p{i}": {f"f{j}": "é" * 200 for j in range(5)} for i in range(3)}  # 15 x 400 B > 4 KiB
    assert len(json.dumps(heavy, ensure_ascii=False).encode()) > MAX_SERIALIZED_BYTES
    assert "4096 bytes" in (extensions_problem(heavy) or "")
