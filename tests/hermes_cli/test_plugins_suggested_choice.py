"""``suggested`` on a ``pre_tool_call`` approve verdict: parsed like ``yolo_exempt`` (nothing is trusted), handed
to the gate only when set, and never a reason to approve."""

import pytest

from hermes_cli.plugins import _get_pre_tool_call_directive_details, resolve_pre_tool_block


def _details(monkeypatch, results):
    monkeypatch.setattr("hermes_cli.plugins.invoke_hook", lambda hook_name, **kwargs: results)
    return _get_pre_tool_call_directive_details("terminal", {})


@pytest.mark.parametrize("value,expected", [
    ("once", "once"), ("session", "session"), ("always", "always"),
    ("deny", None), ("ALWAYS", None), ("", None), (None, None), (1, None), (True, None), (["once"], None),
])
def test_marker_parsing_keeps_only_a_choice_word(monkeypatch, value, expected):
    verdict = {"action": "approve", "message": "m", "suggested": value}
    assert _details(monkeypatch, [verdict]).suggested == expected


def test_absent_marker_is_none(monkeypatch):
    assert _details(monkeypatch, [{"action": "approve", "message": "m"}]).suggested is None


def test_a_block_carries_no_suggestion(monkeypatch):
    details = _details(monkeypatch, [{"action": "approve", "message": "a", "suggested": "always"},
                                     {"action": "block", "message": "veto"}])
    assert (details.action, details.suggested) == ("block", None)


def test_suggestion_follows_the_approve_that_is_chosen(monkeypatch):
    """The first approve wins unless a yolo-exempt one displaces it; its suggestion goes with it."""
    first = _details(monkeypatch, [
        {"action": "approve", "message": "one", "rule_key": "a", "suggested": "once"},
        {"action": "approve", "message": "two", "rule_key": "b", "suggested": "always"}])
    assert (first.rule_key, first.suggested) == ("a", "once")
    displaced = _details(monkeypatch, [
        {"action": "approve", "message": "one", "rule_key": "a", "suggested": "once"},
        {"action": "approve", "message": "two", "rule_key": "b", "yolo_exempt": True, "suggested": "always"}])
    assert (displaced.rule_key, displaced.yolo_exempt, displaced.suggested) == ("b", True, "always")


@pytest.mark.parametrize("verdict,kwargs", [
    ({"action": "approve", "message": "m", "rule_key": "k", "suggested": "always"}, {"suggested": "always"}),
    ({"action": "approve", "message": "m", "rule_key": "k", "suggested": "deny"}, {}),
    ({"action": "approve", "message": "m", "rule_key": "k"}, {}),
])
def test_gate_receives_suggestion_only_when_set(monkeypatch, verdict, kwargs):
    seen = {}
    monkeypatch.setattr("hermes_cli.plugins.invoke_hook", lambda hook_name, **kw: [verdict])

    def _gate(tool_name, reason, **kw):
        seen.update({k: v for k, v in kw.items() if k == "suggested"})
        return {"approved": True, "message": None}

    monkeypatch.setattr("approval.gate.request_tool_approval", _gate)
    assert resolve_pre_tool_block("terminal", {}) is None
    assert seen == kwargs


def test_a_suggestion_alone_never_approves(monkeypatch):
    """Without a person's answer the gate denies, whatever the verdict suggests."""
    monkeypatch.setattr("hermes_cli.plugins.invoke_hook", lambda hook_name, **kw: [
        {"action": "approve", "message": "m", "rule_key": "k", "suggested": "always"}])
    monkeypatch.setattr("approval.gate.request_tool_approval",
                        lambda *a, **k: {"approved": False, "message": "denied: nobody answered"})
    assert resolve_pre_tool_block("terminal", {}) == "denied: nobody answered"
