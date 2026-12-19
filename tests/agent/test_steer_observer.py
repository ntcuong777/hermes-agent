"""Delivery receipts are opt-in and never substitute a successful drain for an append."""
from threading import Event, Lock
from types import SimpleNamespace
from typing import Any, Callable
from unittest.mock import AsyncMock, patch

import pytest

from agent import steer_observer
from agent.agent_runtime_helpers import apply_pending_steer_to_tool_results
from agent.interrupt_control import InterruptControlMixin
from hermes_cli import plugins


def test_no_observer_preserves_the_existing_call_and_reply(monkeypatch):
    monkeypatch.setattr(plugins, "invoke_hook", lambda *_: [])
    watch = steer_observer.observer("steer", lambda *_: None)
    assert watch is None
    assert steer_observer.kwargs(InterruptControlMixin().steer, watch) == {}
    assert steer_observer.ack(watch) == {}


def test_empty_batch_requeues_then_only_the_real_insertion_fires(monkeypatch):
    monkeypatch.setattr(plugins, "invoke_hook", lambda *_: [True])
    agent = InterruptControlMixin()
    agent._pending_steer_lock = Lock()
    agent._pending_steer = None
    events = []
    messages = [{"role": "assistant", "content": "working"}]

    def publish(payload):
        events.append((payload, messages[-1].get("display_kind")))

    watch = steer_observer.observer("steer", publish)
    agent.steer("later", **steer_observer.kwargs(agent.steer, watch))
    apply_pending_steer_to_tool_results(agent, messages, 1)
    assert not events
    messages.append({"role": "tool", "content": "result"})
    apply_pending_steer_to_tool_results(agent, messages, 1)
    assert events == [(steer_observer.ack(watch), "steer")]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "phase, observe",
    [("model", True), ("tools", True), ("gap", True), ("model", False)],
)
async def test_running_goal_receipt_follows_user_append(
    monkeypatch: pytest.MonkeyPatch, phase: str, observe: bool,
) -> None:
    from agent.conversation_loop import _apply_active_turn_redirect
    from gateway import session_control_actions
    from gateway.session_busy_controls import correct

    pause = AsyncMock()
    monkeypatch.setattr(session_control_actions, "has_running_goal", lambda *_: True)
    monkeypatch.setattr(session_control_actions, "pause_interrupted_goal", pause)
    monkeypatch.setattr(plugins, "invoke_hook", lambda *a, **kw: [True] if observe else [])
    agent = InterruptControlMixin()
    agent._pending_steer_lock = Lock()
    agent._pending_steer = None
    agent._interrupt_requested = False
    agent._strip_think_blocks = lambda text: text
    agent._executing_tools = phase == "tools"
    agent._model_request_active = Event()
    if phase == "model":
        agent._model_request_active.set()
    messages = [{"role": "tool", "content": "result"}]
    events = []

    async def running(sid: str, generation: int, apply: Callable[[], dict]) -> dict:
        assert (sid, generation) == ("current", 4)
        return apply()

    def publish(sid: str, generation: int, kind: str, data: dict[str, Any]) -> None:
        events.append((sid, generation, kind, data, messages[-1].copy()))

    authority = SimpleNamespace(
        authorize=lambda *_: None, epoch=1, runner=None, sessions={},
        with_running_generation_async=running, publish_execution=publish,
        steer_agent=lambda *args, **kw: (agent, False),
    )
    connection = SimpleNamespace(authority=authority, actor=None)
    ref = SimpleNamespace(session_id="current")
    params = {"session_id": "current", "execution_generation": 4, "text": "correction"}
    with patch.object(
        InterruptControlMixin, "redirect", autospec=True, side_effect=InterruptControlMixin.redirect,
    ) as redirect:
        result = await correct(connection, ref, params, verb="steer")
    assert result["status"] == "queued"
    redirect.assert_called_once()
    pause.assert_awaited_once()
    assert not events
    if phase == "model":
        drained = agent._drain_pending_redirect()
        assert drained == "correction"
        assert not events
        _apply_active_turn_redirect(agent, messages, drained)
    else:
        assert not agent._has_pending_redirect()
        apply_pending_steer_to_tool_results(agent, messages, 1)
        assert messages[-1]["display_kind"] == "steer"
    assert messages[-1]["role"] == "user"
    assert "correction" in messages[-1]["content"]
    if observe:
        assert events == [
            ("current", 4, "steer.injected", {"steer_id": result["steer_id"]}, messages[-1])
        ]
    else:
        assert "steer_id" not in result
        assert not events
