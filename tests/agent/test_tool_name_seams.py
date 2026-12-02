"""The transform_request_tools seam (fail-open, first valid list wins)."""

from __future__ import annotations

from types import SimpleNamespace

from hermes_cli import lifecycle
from agent.chat_completion_helpers import _apply_request_tools_hook
from hermes_cli.fork_hooks import FORK_HOOKS

TOOLS = [{"type": "function", "function": {"name": "terminal"}}]


def _hook(monkeypatch, results=None, boom=False):
    seen = {}

    def invoke(hook_name, **kw):
        seen[hook_name] = kw
        if boom:
            raise RuntimeError("plugin broke")
        return results or []

    monkeypatch.setattr(lifecycle, "invoke_hook", invoke)
    return seen


def test_both_hooks_are_registered_names():
    assert "transform_request_tools" in FORK_HOOKS


def test_request_tools_first_valid_list_wins_and_the_agents_list_is_untouched(monkeypatch):
    renamed = [{"type": "function", "function": {"name": "bash"}}]
    seen = _hook(monkeypatch, [None, "x", [], renamed])
    agent = SimpleNamespace(tools=TOOLS, provider="anthropic", model="m")
    assert _apply_request_tools_hook(agent, agent.tools) == renamed
    assert agent.tools == TOOLS
    assert seen["transform_request_tools"]["provider"] == "anthropic"


def test_request_tools_fail_open(monkeypatch):
    _hook(monkeypatch, boom=True)
    agent = SimpleNamespace(provider="p", model="m")
    assert _apply_request_tools_hook(agent, TOOLS) is TOOLS
    _hook(monkeypatch, [None])
    assert _apply_request_tools_hook(agent, TOOLS) is TOOLS
    assert _apply_request_tools_hook(agent, []) == []
