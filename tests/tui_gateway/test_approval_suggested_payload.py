"""``suggested`` in the approval payload the TUI and the desktop read (``_approval_request_payload``).

Absent, the payload is what it was. Present, it stays only when it is one of the choices the payload offers."""

import pytest

from tui_gateway import server


def _payload(**data):
    return server._approval_request_payload({"command": "ls", "description": "d", **data})


def test_absent_changes_nothing():
    plain = _payload()
    assert "suggested" not in plain
    assert plain["choices"] == ["once", "session", "always", "deny"]


@pytest.mark.parametrize("value", ["once", "session", "always"])
def test_offered_suggestion_is_kept_and_choices_do_not_move(value):
    payload = _payload(suggested=value)
    assert payload["suggested"] == value
    assert payload["choices"] == _payload()["choices"]


@pytest.mark.parametrize("value", ["deny", "nope", "", None, 3, ["once"]])
def test_suggested_deny_or_unknown_dropped(value):
    assert "suggested" not in _payload(suggested=value)


@pytest.mark.parametrize("flags", [
    {"smart_denied": True}, {"allow_session": False}, {"allow_session": False, "allow_permanent": False},
])
def test_dropped_when_not_in_choices_for_session_and_always(flags):
    assert _payload(**flags)["choices"] == ["once", "deny"]
    assert "suggested" not in _payload(suggested="always", **flags)
    assert "suggested" not in _payload(suggested="session", **flags)
    assert _payload(suggested="once", **flags)["suggested"] == "once"


def test_always_dropped_when_only_the_permanent_tier_is_off():
    payload = _payload(allow_permanent=False, suggested="always")
    assert payload["choices"] == ["once", "session", "deny"] and "suggested" not in payload
    assert _payload(allow_permanent=False, suggested="session")["suggested"] == "session"


def test_dropped_on_a_deny_only_mcp_card():
    mcp = {"server": "s", "tool": "t", "arguments_cut": True}
    payload = _payload(mcp=mcp, suggested="once")
    assert payload["choices"] == ["deny"] and "suggested" not in payload


def test_dropped_against_explicit_choices():
    payload = _payload(choices=["once", "deny"], suggested="always")
    assert payload["choices"] == ["once", "deny"] and "suggested" not in payload


def test_contract_names_the_field_and_refuses_deny():
    from pydantic import ValidationError
    from tui_gateway.contracts.common import PendingApproval
    from tui_gateway.contracts.server_requests import ApprovalRequestParams

    assert ApprovalRequestParams(session_id="s", request_id="r", suggested="always").suggested.value == "always"
    assert ApprovalRequestParams(session_id="s", request_id="r").suggested is None
    with pytest.raises(ValidationError):
        ApprovalRequestParams(session_id="s", request_id="r", suggested="deny")
    assert PendingApproval(suggested="session").suggested == "session"
