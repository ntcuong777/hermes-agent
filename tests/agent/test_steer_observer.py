"""Delivery receipts are opt-in and never substitute a successful drain for an append."""
from threading import Lock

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
