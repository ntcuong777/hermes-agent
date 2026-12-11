"""The suggested approval choice, gate side (case table rows 1 to 4 of nono-sandbox suggested-choice.json).

A plugin may name one of once, session or always as the SUGGESTED answer of an ask. The gate keeps it only
when it is one of the choices actually offered, carries it in the approval data, and never lets it answer
for a person: a timeout, a refusal and an empty room stay a deny.
"""

import pytest

from approval import context as approval_context
from approval import gate as approval
from approval.gate import request_tool_approval
from approval.suggested import SUGGESTABLE, valid_suggested


@pytest.fixture(autouse=True)
def _isolated(monkeypatch):
    monkeypatch.setattr(approval, "get_current_session_key", lambda default="default": "suggested-session")
    monkeypatch.setattr(approval, "is_approved", lambda sk, pk: False)
    monkeypatch.setattr(approval, "is_current_session_yolo_enabled", lambda: False)
    monkeypatch.setattr(approval, "_YOLO_MODE_FROZEN", False, raising=False)
    monkeypatch.setattr(approval_context, "_get_approval_mode", lambda: "manual")
    for var in ("HERMES_SINGLE_QUERY_SESSION", "HERMES_CRON_SESSION", "HERMES_INTERACTIVE", "HERMES_SESSION_PLATFORM"):
        monkeypatch.delenv(var, raising=False)


@pytest.fixture
def gateway(monkeypatch):
    """A gateway ask whose notify callback exists; ``seen`` collects the approval data the surfaces would read."""
    class Seen(list):
        answer: dict = {}

    seen = Seen()
    answer = seen.answer = {"resolved": True, "choice": "once", "reason": None}
    monkeypatch.setenv("HERMES_EXEC_ASK", "1")
    monkeypatch.setattr(approval, "_gateway_notify_cb", lambda _sk: (lambda *a, **k: True))

    def wait(session_key, notify_cb, data, **kwargs):
        seen.append(dict(data))
        return dict(answer)

    monkeypatch.setattr(approval, "_await_gateway_decision", wait)
    return seen


# -- the one validator -------------------------------------------------------------------------------

@pytest.mark.parametrize("value", SUGGESTABLE)
def test_valid_suggested_keeps_an_offered_choice(value):
    assert valid_suggested(value, ["once", "session", "always", "deny"]) == value


@pytest.mark.parametrize("value", ["deny", "Always", " once", "", "yes", None, 1, True, ["once"], {"a": 1}])
def test_suggested_deny_or_unknown_dropped(value):
    assert valid_suggested(value, ["once", "session", "always", "deny"]) is None


@pytest.mark.parametrize("value,offered", [("always", ["once", "deny"]), ("session", ["once", "deny"]),
                                           ("always", ["once", "session", "deny"]), ("once", ["deny"])])
def test_dropped_when_not_in_choices(value, offered):
    assert valid_suggested(value, offered) is None


# -- the gate carries it exactly like yolo_exempt: kwarg to approval data ------------------------------------

def test_absent_changes_nothing(gateway):
    request_tool_approval("request_permission", "open a folder", rule_key="k")
    (data,) = gateway
    assert "suggested" not in data
    assert data["allow_session"] is True and data["allow_permanent"] is True


@pytest.mark.parametrize("value", SUGGESTABLE)
def test_offered_suggestion_reaches_the_approval_data(gateway, value):
    request_tool_approval("request_permission", "open a folder", rule_key="k", suggested=value)
    assert gateway[0]["suggested"] == value


@pytest.mark.parametrize("value", ["deny", "nonsense", None, 7])
def test_invalid_suggestion_never_reaches_the_approval_data(gateway, value):
    request_tool_approval("request_permission", "open a folder", rule_key="k", suggested=value)
    assert "suggested" not in gateway[0]


def test_dropped_on_a_one_shot_ask(gateway, monkeypatch):
    """A manual-only class offers once and deny alone, so a suggestion of session or always is dropped."""
    monkeypatch.setattr(approval, "SMART_MANUAL_ONLY_DESCRIPTIONS", frozenset({"plugin_rule:k"}))
    request_tool_approval("request_permission", "open a folder", rule_key="k", suggested="always")
    assert gateway[0]["allow_permanent"] is False
    assert "suggested" not in gateway[0]


def test_once_survives_a_one_shot_ask(gateway, monkeypatch):
    monkeypatch.setattr(approval, "SMART_MANUAL_ONLY_DESCRIPTIONS", frozenset({"plugin_rule:k"}))
    request_tool_approval("request_permission", "open a folder", rule_key="k", suggested="once")
    assert gateway[0]["suggested"] == "once"


# -- fail closed: a suggestion never answers -----------------------------------------------------------------

def test_timeout_with_suggested_still_denies(gateway):
    gateway.answer.update(resolved=False, choice=None)
    res = request_tool_approval("request_permission", "open a folder", rule_key="k", suggested="always")
    assert gateway[0]["suggested"] == "always"
    assert res["approved"] is False


def test_explicit_deny_with_suggested_still_denies(gateway):
    gateway.answer.update(choice="deny")
    res = request_tool_approval("request_permission", "open a folder", rule_key="k", suggested="once")
    assert res["approved"] is False


def test_suggested_is_not_a_grant_or_a_persisted_choice(gateway):
    """Only the person's answer reaches _persist_choice: a suggestion alone stores nothing."""
    approval._session_approved.clear()
    gateway.answer.update(resolved=False, choice=None)
    request_tool_approval("request_permission", "open a folder", rule_key="k", suggested="always")
    assert not approval._session_approved.get("suggested-session")


@pytest.mark.parametrize("env", [{"HERMES_CRON_SESSION": "1"},
                                 {"HERMES_SESSION_PLATFORM": "webhook", "HERMES_EXEC_ASK": "1"}])
def test_no_human_still_denies_with_suggested(monkeypatch, env):
    for var, value in env.items():
        monkeypatch.setenv(var, value)
    monkeypatch.setattr(approval, "_human_decision", lambda *a, **k: pytest.fail("nobody can answer"))
    for getter in ("_get_single_query_approval_mode", "_get_cron_approval_mode", "_get_unattended_approval_mode"):
        monkeypatch.setattr(approval_context, getter, lambda: "deny")
    plain = request_tool_approval("email_send", "send it", rule_key="k")
    hinted = request_tool_approval("email_send", "send it", rule_key="k", suggested="always")
    assert plain["approved"] is False and hinted == plain


def test_cli_prompt_ignores_suggested(monkeypatch):
    """The plain CLI is out of scope: its prompt gets no new argument and a timeout stays a deny."""
    seen = {}
    monkeypatch.setattr(approval, "_is_interactive_cli", lambda: True)
    monkeypatch.setattr(approval, "_is_gateway_approval_context", lambda: False)
    monkeypatch.setattr(approval_context, "_is_gateway_approval_context", lambda: False)

    def prompt(command, description, **kwargs):
        seen.update(kwargs)
        return "timeout"

    monkeypatch.setattr(approval, "prompt_dangerous_approval", prompt)
    res = request_tool_approval("request_permission", "open a folder", rule_key="k", suggested="always")
    assert res["approved"] is False
    assert "suggested" not in seen
