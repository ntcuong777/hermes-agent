"""``session.stats`` types ``status_fields`` as ``Usage`` does: core adds it (hook ``transform_status_bar_fields``), so it is
a declared field, not a plugin extra."""

import pytest

from tui_gateway.contracts.canonical import SessionStats


def test_the_session_stats_result_types_status_fields_like_usage():
    stats = {
        "input_tokens": 0, "output_tokens": 0, "cache_read_tokens": 0, "cache_write_tokens": 0, "prompt_tokens": 0,
        "completion_tokens": 0, "total_tokens": 0, "reasoning_tokens": 0, "api_calls": 0, "last_prompt_tokens": 0,
        "context_tokens": 0, "compression_count": 0, "last_turn_tokens": 0, "active_subagents": 0, "model": "m",
        "provider": "p",
    }
    segment = {"id": "quota", "text": "5h 20%", "tone": "good", "min_cols": 80}
    parsed = SessionStats.model_validate({**stats, "status_fields": [segment]})
    assert parsed.status_fields[0].text == "5h 20%"
    assert SessionStats.model_validate(stats).status_fields is None
    with pytest.raises(ValueError, match="text"):
        SessionStats.model_validate({**stats, "status_fields": [{"id": "quota"}]})
