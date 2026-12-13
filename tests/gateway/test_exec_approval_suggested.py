"""The suggested approval choice on gateway platforms (case table rows 1 to 3 of nono-sandbox suggested-choice.json).

Absent, every card is what it was. Present and offered, the suggested choice takes the ``primary`` style and the
button order never moves; a suggestion the card does not offer changes nothing.
"""

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

from approval.suggested import card_suggestion, current_card_suggestion
from gateway.config import Platform, PlatformConfig
from gateway.platforms.base import BasePlatformAdapter, ExecApprovalPrompt, SendResult
from gateway.run_turn_runner import TurnRunner


class _Buttons(BasePlatformAdapter):
    def __init__(self):
        super().__init__(PlatformConfig(enabled=True), Platform.TELEGRAM)
        self.prompts: list[ExecApprovalPrompt] = []
        self.seen_suggestion: list[Any] = []

    async def connect(self, *, is_reconnect: bool = False) -> bool:
        return True

    async def disconnect(self) -> None:
        pass

    async def send(self, *a: Any, **k: Any) -> SendResult:
        return SendResult(success=True)

    async def get_chat_info(self, chat_id: str) -> dict[str, Any]:
        return {}

    async def _send_exec_approval_prompt(self, prompt: ExecApprovalPrompt) -> SendResult:
        self.prompts.append(prompt)
        self.seen_suggestion.append(current_card_suggestion())
        return SendResult(success=True, message_id="m1")


def _rows(adapter: _Buttons, **kwargs):
    rows = adapter._exec_approval_actions(**{"allow_permanent": True, "allow_session": True,
                                             "smart_denied": False, **kwargs})
    return [(choice, style) for _, choice, style in rows]


TODAY_STYLES = [("once", "primary"), ("session", ""), ("always", ""), ("deny", "danger")]


def test_absent_changes_nothing():
    adapter = _Buttons()
    assert _rows(adapter) == TODAY_STYLES
    assert _rows(adapter, suggested=None) == TODAY_STYLES


@pytest.mark.parametrize("pick,expected", [
    ("once", TODAY_STYLES),
    ("session", [("once", ""), ("session", "primary"), ("always", ""), ("deny", "danger")]),
    ("always", [("once", ""), ("session", ""), ("always", "primary"), ("deny", "danger")]),
])
def test_gateway_primary_moves_only_if_offered(pick, expected):
    assert _rows(_Buttons(), suggested=pick) == expected


@pytest.mark.parametrize("flags,offered_rows", [
    ({"smart_denied": True}, [("once", "primary"), ("deny", "danger")]),
    ({"allow_session": False}, [("once", "primary"), ("deny", "danger")]),
    ({"allow_permanent": False}, [("once", "primary"), ("session", ""), ("deny", "danger")]),
])
@pytest.mark.parametrize("pick", ["always", "session", "deny", "bogus", "", 3])
def test_stays_on_once_and_deny_styles_when_not_offered(flags, offered_rows, pick):
    rows = _rows(_Buttons(), suggested=pick, **flags)
    if pick == "session" and flags == {"allow_permanent": False}:
        assert rows == [("once", ""), ("session", "primary"), ("deny", "danger")]
    else:
        assert rows == offered_rows


def test_order_and_labels_never_change():
    adapter = _Buttons()
    plain = adapter._exec_approval_actions(allow_permanent=True, allow_session=True, smart_denied=False)
    moved = adapter._exec_approval_actions(allow_permanent=True, allow_session=True, smart_denied=False,
                                           suggested="always")
    assert [r[:2] for r in plain] == [r[:2] for r in moved]


@pytest.mark.asyncio
async def test_send_exec_approval_card_carries_the_validated_suggestion():
    adapter = _Buttons()
    await adapter.send_exec_approval("chat", "rm -rf /tmp/x", "sess", description="d", suggested="always")
    await adapter.send_exec_approval("chat", "rm -rf /tmp/x", "sess", description="d", suggested="always",
                                     smart_denied=True)
    await adapter.send_exec_approval("chat", "rm -rf /tmp/x", "sess", description="d")
    first, smart, plain = adapter.prompts
    assert first.suggested == "always" and adapter.seen_suggestion[0] == "always"
    assert [(c, s) for _, c, s in first.actions if s == "primary"] == [("always", "primary")]
    assert smart.suggested is None and adapter.seen_suggestion[1] is None
    assert plain.suggested is None and adapter.seen_suggestion[2] is None
    assert [c for _, c, _ in plain.actions] == ["once", "session", "always", "deny"]
    assert current_card_suggestion() is None  # the scope closed


@pytest.mark.asyncio
async def test_deny_only_card_drops_the_suggestion(monkeypatch):
    """A command that cannot be shown whole leaves Deny only: nothing is highlighted but Deny's own style."""
    async def never_whole(*a, **k):
        return False

    monkeypatch.setattr("gateway.platforms.base.card_shows_whole_command", never_whole)
    adapter = _Buttons()
    await adapter.send_exec_approval("chat", "x" * 50, "sess", suggested="always")
    (prompt,) = adapter.prompts
    assert prompt.suggested is None
    assert [(c, s) for _, c, s in prompt.actions] == [("deny", "danger")]
    assert adapter.seen_suggestion == [None]


def _render(adapter, data: dict) -> None:
    loop = asyncio.new_event_loop()
    turn = object.__new__(TurnRunner)
    turn._ctx = SimpleNamespace(_status_adapter=adapter, _status_chat_id="chat", session_key="sess",
                                _status_thread_metadata=None, _run_still_current=lambda: True)
    turn._schedule = lambda coro, _m: SimpleNamespace(result=lambda timeout=None: loop.run_until_complete(coro))
    turn._close_native_stream_boundary = lambda *_a, **_k: True
    try:
        turn._render_approval_sync({"command": "ls", "description": "d", "request_id": "r1", **data})
    finally:
        loop.close()


class _Recording(_Buttons):
    async def send_exec_approval(self, **kwargs):  # the runner's call, exactly as it makes it
        self.calls = getattr(self, "calls", []) + [kwargs]
        return SendResult(success=True, message_id="m")


def test_runner_passes_suggested_only_when_the_data_has_a_choice_word():
    adapter = _Recording()
    for data in ({}, {"suggested": "deny"}, {"suggested": None}, {"suggested": "always"}, {"suggested": "session"}):
        _render(adapter, data)
    keys = [("suggested" in call, call.get("suggested")) for call in adapter.calls]
    assert keys == [(False, None), (False, None), (False, None), (True, "always"), (True, "session")]


# -- the Discord card has fixed buttons: it reads the scope ---------------------------------------------------

def _discord_view(monkeypatch, **kwargs):
    from plugins.platforms.discord.adapter import ExecApprovalView
    removed = []
    monkeypatch.setattr(ExecApprovalView, "remove_item", lambda self, item: removed.append(item.style_name),
                        raising=False)
    items = {name: SimpleNamespace(style=style, label=name, style_name=name)
             for name, style in (("allow_once", "green"), ("allow_session", "grey"), ("allow_always", "blurple"),
                                 ("deny", "red"))}
    # Installed on the instance, before the card's own removals and highlight: a real discord.py View sets one
    # instance attribute per button, which would hide class attributes (the mocked View sets none).
    monkeypatch.setattr(ExecApprovalView, "_localize_buttons", lambda self, **_labels: self.__dict__.update(items),
                        raising=False)
    ExecApprovalView(session_key="s", allowed_user_ids=set(), **kwargs)
    return items, removed


def test_discord_card_without_a_suggestion_keeps_its_fixed_styles(monkeypatch):
    items, _ = _discord_view(monkeypatch)
    assert {n: i.style for n, i in items.items()} == {
        "allow_once": "green", "allow_session": "grey", "allow_always": "blurple", "deny": "red"}


def test_discord_card_highlights_the_suggested_button_only_if_offered(monkeypatch):
    with card_suggestion("always"):
        items, _ = _discord_view(monkeypatch)
    import discord

    assert items["allow_always"].style == "green" and items["allow_once"].style == discord.ButtonStyle.grey
    assert items["deny"].style == "red"
    with card_suggestion("always"):  # session tier off: always is not on the card, so nothing moves
        items, removed = _discord_view(monkeypatch, allow_session=False)
    assert items["allow_once"].style == "green" and "allow_always" in removed


def test_discord_card_ignores_a_suggestion_it_does_not_know(monkeypatch):
    with card_suggestion("deny"):
        items, _ = _discord_view(monkeypatch)
    assert items["allow_once"].style == "green" and items["deny"].style == "red"
