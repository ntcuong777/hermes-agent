"""Tests for gateway /compress user-facing messaging."""

from datetime import datetime
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from gateway.config import GatewayConfig, Platform, PlatformConfig
from gateway.platforms.event import MessageEvent
from gateway.session import SessionEntry, SessionSource, build_session_key


def _make_source() -> SessionSource:
    return SessionSource(
        platform=Platform.TELEGRAM,
        user_id="u1",
        chat_id="c1",
        user_name="tester",
        chat_type="dm",
    )


def _make_event(text: str = "/compress") -> MessageEvent:
    return MessageEvent(text=text, source=_make_source(), message_id="m1")


def _make_history() -> list[dict[str, str]]:
    return [
        {"role": "user", "content": "one"},
        {"role": "assistant", "content": "two"},
        {"role": "user", "content": "three"},
        {"role": "assistant", "content": "four"},
    ]


def _make_runner(history: list[dict[str, str]]):
    from gateway.run import GatewayRunner

    runner = object.__new__(GatewayRunner)
    runner.config = GatewayConfig(
        platforms={Platform.TELEGRAM: PlatformConfig(enabled=True, token="***")}
    )
    session_entry = SessionEntry(
        session_key=build_session_key(_make_source()),
        session_id="sess-1",
        created_at=datetime.now(),
        updated_at=datetime.now(),
        platform=Platform.TELEGRAM,
        chat_type="dm",
    )
    runner.session_store = MagicMock()
    runner.session_store.get_or_create_session.return_value = session_entry
    runner.session_store.load_transcript.return_value = history
    runner.session_store.rewrite_transcript = MagicMock()
    runner.session_store.update_session = MagicMock()
    runner.session_store._save = MagicMock()
    runner._session_db = None
    return runner


@pytest.mark.asyncio
async def test_compress_command_sends_started_ack_before_compressing(monkeypatch, request):
    """Manual /compress answers only when the whole compress finishes. The plugin sends one
    ack line before the summariser runs. A delivery failure must never fail the compress."""
    cs_compress_ack = pytest.importorskip("cs_compress_ack")
    from agent import i18n_layers

    locale = Path(cs_compress_ack.__file__).resolve().parents[1] / "fork-locales" / "locales" / "en.yaml"
    entry = i18n_layers.register_pack(
        "en", i18n_layers.CORE_SURFACE, i18n_layers.load_locale_source(locale), source="plugin:fork-locales"
    )
    request.addfinalizer(lambda: i18n_layers.unregister_pack(entry))
    cs_compress_ack.install(monkeypatch)
    history = _make_history()
    runner = _make_runner(history)

    agent_instance = MagicMock()
    agent_instance.shutdown_memory_provider = MagicMock()
    agent_instance.close = MagicMock()
    agent_instance._cached_system_prompt = ""
    agent_instance.tools = None
    agent_instance.context_compressor.has_content_to_compress.return_value = True
    agent_instance.context_compressor._last_compress_aborted = False
    agent_instance.context_compressor._last_summary_fallback_used = False
    agent_instance.context_compressor._last_summary_dropped_count = 0
    agent_instance.context_compressor._last_summary_error = None
    agent_instance.context_compressor._last_aux_model_failure_model = None
    agent_instance.context_compressor._last_aux_model_failure_error = None
    agent_instance.session_id = "sess-1"
    compressed = [history[0], {"role": "assistant", "content": "compressed summary"}, history[-1]]
    agent_instance._compress_context.return_value = (compressed, "")
    agent_instance._compression_skipped_due_to_lock = False

    sent: list[str] = []

    adapter = MagicMock()
    adapter.send = AsyncMock(side_effect=lambda _chat, text, **_kw: sent.append(text))
    runner._delivery_adapter_for = MagicMock(return_value=adapter)

    async def _run_compress():
        with (
            patch.object(runner, "_resolve_session_agent_runtime",
                         return_value=("test-model", {"api_key": "test-key"})),
            patch.object(runner, "_build_manual_compression_agent", AsyncMock(return_value=agent_instance)),
            patch("agent.model_metadata.estimate_request_tokens_rough", return_value=100),
        ):
            return await runner._handle_compress_command(_make_event())

    result = await _run_compress()

    assert "Compressed:" in result
    assert sent and "Compressing" in sent[0], f"no started ack before the result: {sent!r}"

    # An undeliverable ack must not fail the compress.
    sent.clear()
    adapter.send = AsyncMock(side_effect=RuntimeError("chat unreachable"))
    result = await _run_compress()
    assert "Compressed:" in result

    # A local slash.exec (Desktop/TUI) has no delivering adapter; its ack rides the
    # command sink instead, and the adapter is not touched.
    sent.clear()
    from gateway.session_command_sink import capture

    with capture() as sink:
        result = await _run_compress()
    assert "Compressed:" in result
    assert sent == []
    assert any("Compressing" in notice for notice in sink.notices), sink.notices
