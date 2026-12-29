"""A chat is never handed to the auto-reset when the system prompt and tool schemas alone fill the window.

Compaction only shrinks messages, so ``compression_exhausted`` (the gateway's cue to reset the session) would
drop a chat that is not what is too big. A chat that is too big because of its messages still gets it.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from run_agent import AIAgent

_HUGE = "x" * 40_000  # ~10,000 tokens by the chars/4 rule
_WINDOW = 4_000
_NOTICE = "tool list and system prompt alone are larger than this model's window"


def _agent(*, system_prompt="You are helpful.", tool_description="Echo."):
    tools = [{"type": "function", "function": {
        "name": "echo", "description": tool_description, "parameters": {"type": "object", "properties": {}}}}]
    with (
        patch("tools.schemas.get_tool_definitions", return_value=tools),
        patch("tools.schemas.check_toolset_requirements", return_value={}),
        patch("agent.process_bootstrap.OpenAI"),
    ):
        agent = AIAgent(
            api_key="test-key-1234567890", base_url="https://openrouter.ai/api/v1",
            quiet_mode=True, skip_context_files=True, skip_memory=True,
        )
    agent.client = MagicMock()
    agent._cached_system_prompt = system_prompt
    agent._use_prompt_caching = False
    agent.save_trajectories = False
    agent.compression_enabled = True
    agent.context_compressor._resolved_context_length = _WINDOW
    agent._compress_context = lambda messages, _system, **_kwargs: (messages, system_prompt)
    return agent


def _preflight_compresses(agent):
    """Turn-start compaction runs on this turn (and, stubbed, reclaims nothing)."""
    agent.context_compressor.protect_first_n = agent.context_compressor.protect_last_n = 0
    agent.context_compressor.threshold_tokens = 1
    agent.context_compressor.should_compress = MagicMock(return_value=True)
    agent.context_compressor.should_defer_preflight_to_real_usage = MagicMock(return_value=False)
    agent.context_compressor.get_active_compression_failure_cooldown = MagicMock(return_value=None)
    return agent


def _run(agent, history):
    with (
        patch.object(agent, "_persist_session"),
        patch.object(agent, "_save_trajectory"),
        patch.object(agent, "_cleanup_task_resources"),
    ):
        return agent.run_conversation("continue", conversation_history=history)


def _history(size=10):
    return [{"role": "user", "content": "old " * size}, {"role": "assistant", "content": "answer " * size}]


@pytest.mark.parametrize("oversized", [{"system_prompt": _HUGE}, {"tool_description": _HUGE}],
                         ids=["system_prompt", "tool_schemas"])
def test_a_fixed_prompt_over_the_window_keeps_the_chat_and_says_why(oversized):
    from gateway.run import _normalize_empty_agent_response, _sanitize_gateway_final_response

    agent, history = _preflight_compresses(_agent(**oversized)), _history()
    result = _run(agent, history)

    agent.client.chat.completions.create.assert_not_called()
    assert result["failed"] is True
    assert "compression_exhausted" not in result
    assert result["failure_reason"] == "context_overflow"  # still not appended to the oversized transcript
    assert [m["content"] for m in result["messages"]] == [m["content"] for m in history]
    reply = result["final_response"]
    assert _NOTICE in reply and "of 4,000 tokens" in reply and "your chat is kept" in reply
    assert result["error"] == reply
    # The chat surface delivers it, not the generic "start a fresh conversation" text.
    assert _sanitize_gateway_final_response("telegram", _normalize_empty_agent_response(result, reply)) == reply


def test_messages_over_the_window_still_report_compression_exhausted():
    agent = _preflight_compresses(_agent())
    result = _run(agent, _history(size=5_000))

    agent.client.chat.completions.create.assert_not_called()
    assert result["compression_exhausted"] is True
    assert _NOTICE not in result["final_response"]


@pytest.mark.parametrize("system_prompt,exhausted", [(_HUGE, False), ("You are helpful.", True)],
                         ids=["fixed_prompt_too_big", "messages_too_big"])
def test_the_same_rule_holds_when_the_provider_reports_the_overflow(system_prompt, exhausted):
    agent = _agent(system_prompt=system_prompt)
    agent.context_compressor._resolved_context_length = 200_000  # preflight sees room; the provider does not
    error = Exception("This model's maximum context length is 8192 tokens. However, your messages resulted in "
                      "95000 tokens. Please reduce the length of the messages.")
    error.status_code = 400
    agent.client.chat.completions.create.side_effect = error

    result = _run(agent, _history())

    assert result["failed"] is True
    assert bool(result.get("compression_exhausted")) is exhausted
    assert (_NOTICE in result["final_response"]) is not exhausted
