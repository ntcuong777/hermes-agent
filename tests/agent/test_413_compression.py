"""Fork request-size regressions and upstream overflow guards.

The rest of this file is replaced by
``tests/agent/compaction/test_compaction_r1_agent_properties/test_overflow_413_and_timeouts_properties.py``.
The two upstream tests left here each guard a branch no zero-mock harness reaches: the restored native checkpoint needs the
real Codex Responses route (the loopback fake serves chat completions only), and the assembled-request recheck after
a marginal compaction is masked in a real flow by the wait-for-real-usage rule. ``_make_413_error``,
``_mock_response`` and ``_new_test_agent`` stay because ``tests/agent/test_deferred_holder_lifetime.py`` and
``tests/agent/test_deferred_request_fit.py`` import them.
"""

from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from persistence_assembly import open_persistence, profile_scope
from run_agent import AIAgent
from tests.fixtures.storage_read import conversation
from tests.fixtures.storage_seed import seed_messages, seed_session

# ---------------------------------------------------------------------------
# Fast backoff for compression retry tests
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _no_compression_sleep(monkeypatch):
    """Zero every sleep and the compression-retry pause; tests assert behavior, not timing."""
    import time as _time
    monkeypatch.setattr(_time, "sleep", lambda *_a, **_k: None)
    monkeypatch.setattr("agent.turn_interrupt_exit.COMPRESSION_RETRY_PAUSE_S", 0)
    from agent import retry_utils as _retry_utils
    monkeypatch.setattr(_retry_utils, "jittered_backoff", lambda *a, **k: 0.0)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_tool_defs(*names: str) -> list:
    return [
        {
            "type": "function",
            "function": {
                "name": n,
                "description": f"{n} tool",
                "parameters": {"type": "object", "properties": {}},
            },
        }
        for n in names
    ]


def _mock_response(content="Hello", finish_reason="stop", tool_calls=None, usage=None):
    msg = SimpleNamespace(
        content=content,
        tool_calls=tool_calls,
        reasoning_content=None,
        reasoning=None,
    )
    choice = SimpleNamespace(message=msg, finish_reason=finish_reason)
    resp = SimpleNamespace(choices=[choice], model="test/model")
    resp.usage = SimpleNamespace(**usage) if usage else None
    return resp


def _make_413_error(*, use_status_code=True, message="Request entity too large"):
    """Create an exception that mimics a 413 HTTP error."""
    err = Exception(message)
    if use_status_code:
        err.status_code = 413
    return err


def _new_test_agent():
    with (
        patch("tools.schemas.get_tool_definitions", return_value=_make_tool_defs("web_search")),
        patch("tools.schemas.check_toolset_requirements", return_value={}),
        patch("agent.process_bootstrap.OpenAI"),
    ):
        a = AIAgent(
            api_key="test-key-1234567890",
            base_url="https://openrouter.ai/api/v1",
            quiet_mode=True,
            skip_context_files=True,
            skip_memory=True,
        )
        a.client = MagicMock()
        a._cached_system_prompt = "You are helpful."
        a._use_prompt_caching = False
        # Default matches production (`compression.enabled` defaults to True).
        # Overflow-recovery tests below verify that 413 / context-overflow
        # errors DO trigger compression; the disabled-path behavior is
        # covered explicitly by TestOverflowWithCompactionDisabled.
        a.compression_enabled = True
        a.save_trajectories = False
        return a


@pytest.fixture()
def agent():
    return _new_test_agent()


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestPreflightCompression:
    """Preflight compression should compress history before the first API call."""

    def test_provider_overflow_rechecks_complete_request_before_retry(self, agent):
        """Provider-proven overflow bypasses post-compaction estimate deferral.

        The first recovery pass drops message rows but rebuilds a larger
        request. The compressor then awaits real usage, so the old path sent
        that oversized request back to llama.cpp, which may silently truncate
        instead of returning another overflow error. Recovery must run another
        bounded preflight pass first.
        """
        agent.compression_enabled = True
        agent.max_compression_attempts = 2
        agent.context_compressor.context_length = 65_536
        agent.context_compressor.threshold_tokens = 34_078

        overflow = Exception(
            "request (70000 tokens) exceeds the available context size "
            "(65536 tokens)"
        )
        overflow.status_code = 400
        agent.client.chat.completions.create.side_effect = [overflow]

        history = [
            {"role": "user", "content": "earlier question"},
            {"role": "assistant", "content": "earlier answer"},
        ]
        compress_calls = 0

        def _request_pressure(*_args, **_kwargs):
            if agent.client.chat.completions.create.call_count == 0:
                return 30_000
            return 70_000

        def _compress(_messages, *_args, **_kwargs):
            nonlocal compress_calls
            compress_calls += 1
            return (
                [
                    # Really over a quarter of the window: with less, the chat is kept rather than reset.
                    {"role": "user", "content": f"summary {compress_calls} " + "x" * 70_000},
                    {"role": "assistant", "content": "summary acknowledged"},
                ],
                "rebuilt prompt remains oversized",
            )

        with (
            patch(
                "agent.turn_context.estimate_request_tokens_rough",
                return_value=30_000,
            ),
            patch(
                "agent.conversation_loop._midturn_request_pressure_tokens",
                side_effect=_request_pressure,
            ),
            patch.object(
                agent.context_compressor,
                "should_defer_preflight_to_real_usage",
                return_value=True,
            ),
            patch.object(agent, "_compress_context", side_effect=_compress) as mock_compress,
            patch.object(agent, "_persist_session"),
            patch.object(agent, "_save_trajectory"),
            patch.object(agent, "_cleanup_task_resources"),
        ):
            result = agent.run_conversation(
                "continue",
                conversation_history=history,
            )

        assert result["completed"] is False
        assert result["compression_exhausted"] is True
        assert mock_compress.call_count == 2
        assert agent.client.chat.completions.create.call_count == 1

    def test_long_context_tier_recovery_rechecks_complete_request_before_retry(self, agent):
        """The Anthropic long-context 429 handler is the same recovery class.

        It compacts and restarts on row count alone, exactly like the generic
        overflow handler. The rebuilt request must be measured against the
        (now-reduced) window before the provider is retried, so a compaction
        that drops rows but stays oversized fails closed instead of being
        sent again.
        """
        agent.compression_enabled = True
        agent.max_compression_attempts = 2
        agent.context_compressor.context_length = 1_000_000
        agent.context_compressor.threshold_tokens = 500_000

        tier_error = Exception(
            "Extra usage is required for long context requests."
        )
        tier_error.status_code = 429
        agent.client.chat.completions.create.side_effect = [tier_error]

        history = [
            {"role": "user", "content": "earlier question"},
            {"role": "assistant", "content": "earlier answer"},
        ]
        compress_calls = 0

        def _request_pressure(*_args, **_kwargs):
            if agent.client.chat.completions.create.call_count == 0:
                return 30_000
            return 250_000

        def _compress(_messages, *_args, **_kwargs):
            nonlocal compress_calls
            compress_calls += 1
            return (
                [
                    # Really over a quarter of the window: with less, the chat is kept rather than reset.
                    {"role": "user", "content": f"summary {compress_calls} " + "x" * 210_000},
                    {"role": "assistant", "content": "summary acknowledged"},
                ],
                "rebuilt prompt remains oversized",
            )

        def _update_model(*, context_length, **_kwargs):
            agent.context_compressor.context_length = context_length
            agent.context_compressor.threshold_tokens = context_length // 2

        with (
            patch(
                "agent.turn_context.estimate_request_tokens_rough",
                return_value=30_000,
            ),
            patch(
                "agent.conversation_loop._midturn_request_pressure_tokens",
                side_effect=_request_pressure,
            ),
            patch.object(
                agent.context_compressor,
                "should_defer_preflight_to_real_usage",
                return_value=True,
            ),
            patch.object(
                agent.context_compressor, "update_model", side_effect=_update_model
            ),
            patch.object(agent, "_compress_context", side_effect=_compress) as mock_compress,
            patch.object(agent, "_persist_session"),
            patch.object(agent, "_save_trajectory"),
            patch.object(agent, "_cleanup_task_resources"),
        ):
            result = agent.run_conversation(
                "continue",
                conversation_history=history,
            )

        assert result["completed"] is False
        assert result["compression_exhausted"] is True
        assert mock_compress.call_count == 2
        assert agent.client.chat.completions.create.call_count == 1

    def test_restored_native_checkpoint_defers_first_local_compaction(self, tmp_path):
        """A checkpoint restored into a new agent instance must reach its issuer once.

        The in-memory native-checkpoint latch is lost when the process restarts. Rehydrate
        it in an agent constructed after the durable history is reopened, before either
        idle or threshold preflight can summarize the opaque checkpoint using its
        ciphertext-sized rough estimate.
        """
        session_id = "restored-native-checkpoint"
        checkpoint = {
            "type": "compaction",
            "encrypted_content": "opaque-checkpoint",
            "_issuer_kind": "codex_backend",
        }
        with open_persistence(profile_scope(home=tmp_path)) as store:
            seed_session(store, session_id, "test")
            seed_messages(
                store,
                session_id,
                {"role": "user", "content": "before restart"},
                {
                    "role": "assistant",
                    "content": "checkpoint captured",
                    "codex_reasoning_items": [checkpoint],
                },
            )

        with open_persistence(profile_scope(home=tmp_path)) as reopened:
            history = conversation(reopened, session_id)
        assert history[-1]["codex_reasoning_items"] == [checkpoint]

        agent: Any = _new_test_agent()
        assert agent.context_compressor.awaiting_real_usage_after_compression is False
        agent.api_mode = "codex_responses"
        agent.provider = "openai-codex"
        agent.model = "gpt-5.6-sol"
        agent.base_url = "https://chatgpt.com/backend-api/codex"
        agent._base_url_hostname = "chatgpt.com"
        agent._base_url_lower = agent.base_url
        agent.codex_responses_native_compaction = True
        agent.runtime_capabilities = {"native_compaction": True}
        agent.context_compressor.context_length = 200_000
        agent.context_compressor.threshold_tokens = 130_000
        # Exercise the idle pass too: it runs before threshold preflight and must honor
        # the same one-response checkpoint latch on a long-idle restored session.
        from agent.compaction.context_accounting import (
            capture_usage_anchor,
            set_usage_anchor,
        )

        set_usage_anchor(agent, capture_usage_anchor(180_000, 100, history[:1]))
        agent.compression_idle_compact_after_seconds = 1
        agent._last_activity_ts = 0
        response = SimpleNamespace(
            output=[
                SimpleNamespace(
                    type="message",
                    status="completed",
                    content=[SimpleNamespace(type="output_text", text="Resumed")],
                )
            ],
            usage=SimpleNamespace(
                input_tokens=65_000,
                output_tokens=100,
                total_tokens=65_100,
            ),
            status="completed",
            incomplete_details=None,
            model="gpt-5.6-sol",
        )

        with (
            patch(
                "agent.codex_responses_adapter.estimate_native_responses_preflight_tokens",
                return_value=1_300_000,
            ),
            patch.object(agent, "_run_codex_stream", return_value=response) as provider,
            patch.object(agent, "_compress_context") as local_compress,
            patch.object(agent, "_persist_session"),
            patch.object(agent, "_save_trajectory"),
            patch.object(agent, "_cleanup_task_resources"),
        ):
            resumed = agent.run_conversation(
                "after restart", conversation_history=history
            )

        assert resumed["completed"] is True
        assert resumed["final_response"] == "Resumed"
        local_compress.assert_not_called()
        provider.assert_called_once()
        assert agent.context_compressor.awaiting_real_usage_after_compression is False
        assert agent.context_compressor.last_prompt_tokens == 65_000


class TestToolResultPreflightCompression:
    """Compression should trigger when tool results push context past the threshold."""

    def test_mid_turn_retry_compares_fully_assembled_requests(self, agent):
        """API-only context must not make marginal compression look effective."""
        agent.compression_enabled = True
        agent.context_compressor.context_length = 200_000
        agent.context_compressor.threshold_tokens = 130_000

        tc = SimpleNamespace(
            id="tc1", type="function",
            function=SimpleNamespace(name="web_search", arguments='{"query":"test"}'),
        )
        tool_resp = _mock_response(
            content="",
            finish_reason="stop",
            tool_calls=[tc],
        )
        ok_resp = _mock_response(
            content="Done after one compression", finish_reason="stop"
        )
        agent.client.chat.completions.create.side_effect = [tool_resp, ok_resp]

        # First provider request is small. The post-tool check's raw-message
        # estimate (the inner call made by ``estimate_request_tokens_rough``)
        # stays well under threshold, but the tool result pushes the fully
        # assembled pre-API request over it; rebuilding after compression only
        # trims it from 150K to 148K. Raw-message estimation is much smaller,
        # which previously made the no-op pass look successful and allowed two
        # more immediate summaries.
        assembled_estimates = iter(
            [1_000, 25_000, 150_000, 148_000, 148_000, 148_000]
        )

        with (
            patch(
                "agent.model_metadata.estimate_messages_tokens_rough",
                side_effect=lambda *_a, **_k: next(assembled_estimates),
            ),
            patch("tools.calls.handle_function_call", return_value="x" * 100_000),
            patch.object(
                agent,
                "_compress_context",
                side_effect=lambda msgs, *_a, **_k: (
                    msgs,
                    agent._cached_system_prompt,
                ),
            ) as mock_compress,
            patch.object(agent, "_persist_session"),
            patch.object(agent, "_save_trajectory"),
            patch.object(agent, "_cleanup_task_resources"),
        ):
            result = agent.run_conversation("hello")

        assert result["completed"] is True
        assert result["final_response"] == "Done after one compression"
        assert mock_compress.call_count == 1
