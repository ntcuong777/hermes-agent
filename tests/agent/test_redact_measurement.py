"""The measurement seam of agent.redact: neutral alone, and asked by every pass that masks for a name."""

from __future__ import annotations

import pytest

from agent import redact_measurement
from agent.redact import redact_for_egress, redact_sensitive_text

_MASKED_FOR_THE_NAME = [
    "secret_recall=0.9912345",
    '{"secret": 0.871234567}',
    "{'token': '0.871234567'}",
    "--token 0.91347261",
    "token=0.91347261&x=1",
    "+12345678 samples",
]


def _redacted(text: str) -> str:
    return redact_sensitive_text(text, force=True)


@pytest.mark.parametrize("text", _MASKED_FOR_THE_NAME)
def test_masks_everything_without_a_plugin(text):
    assert "***" in _redacted(text)


@pytest.mark.parametrize("text", _MASKED_FOR_THE_NAME)
def test_shows_what_the_seam_calls_a_measurement(monkeypatch, text):
    monkeypatch.setattr(redact_measurement, "is_measurement", lambda name, value: True)
    monkeypatch.setattr(redact_measurement, "is_counted_delta", lambda phone_match: True)
    assert _redacted(text) == text


def test_asks_about_a_url_parameter(monkeypatch):
    text = "https://example.test/report?token=0.91347261"
    assert redact_for_egress(text, urls=True) != text
    monkeypatch.setattr(redact_measurement, "is_measurement",
                        lambda name, value: (name, value) == ("token", "0.91347261"))
    assert redact_for_egress(text, urls=True) == text
