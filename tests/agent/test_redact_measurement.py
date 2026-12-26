"""A metric or a count under a secret-like name is shown; a credential stays masked."""

from __future__ import annotations

import json

import pytest

from agent.redact import redact_approval_display, redact_for_egress, redact_sensitive_text
from agent.redact_measurement import is_measurement

_SURFACES = {
    "sensitive_text": lambda text: redact_sensitive_text(text, force=True),
    "egress": redact_for_egress,
    "approval_display": lambda text: redact_approval_display(text, force=True),
}


@pytest.fixture(params=sorted(_SURFACES))
def redact(request):
    return _SURFACES[request.param]


@pytest.mark.parametrize("text", [
    # metrics under a name that holds a secret word
    '"token": 0.871234567',
    "PASS_RATE=0.9134",
    "auth_precision=0.9912",
    "secret_recall=0.9912345",
    "password_recall: 0.98765432",
    "credential_recall: 0.9123",
    "secret: 0.91347261",
    "Token: precision=0.9134726",
    # percent, exponent, negative
    "token: 91.347261%",
    "token: 1.2345678e-05",
    "secret: -0.9134726",
    # whole numbers under a name with a count or metric word
    "PASS_COUNT=1234567",
    "total_token: 123456789",
    "secretCount: 1234567",
    # deltas, which look like phone numbers
    "recall +1234567 / 2345678",
    "delta +0.0134726 recall, +12345678 samples",
    "+1234567 rows",
    "+12345678 tokens",
    # other name-based passes
    "auth_precision=0.9912, secret_recall=0.9912345.",
    'auth_token = "0.91347261"',
    'field secret: CONCEALED = "0.91347261"',
    "--token 0.91347261",
    "token=0.91347261&x=1",
])
def test_shows_a_measurement(redact, text):
    assert redact(text) == text


@pytest.mark.parametrize("text", [
    '{"token": 0.871234567, "n": 1}',
    '{"token": "0.871234567"}',
    '{"secret": "0.871234567"}',
    '{"output": "{\\"token\\": 0.871234567}"}',
    '{"output": "{\\"token\\": \\"0.871234567\\"}"}',
    "{'token': 0.871234567}",
    "{'token': '0.871234567'}",
])
def test_keeps_structured_text_valid_and_unchanged(redact, text):
    assert redact(text) == text
    if text.startswith('{"'):
        json.loads(redact(text))


def test_shows_a_measurement_in_a_url_query_when_urls_are_redacted():
    text = "https://example.test/report?token=0.91347261"
    assert redact_for_egress(text, urls=True) == text


# Each expected value is what the redactor gave before measurements were shown.
@pytest.mark.parametrize(("text", "expected"), [
    # a whole number under a bare secret name
    ("PASS=1234567", "PASS=***"),
    ("secret: 123456789", "secret: ***"),
    ("token: 123456789", "token: 123456789"),
    # the name ends in a password word
    ("password=1234.5678", "password=***"),
    ("DB_PASSWORD=12.345678", "DB_PASSWORD=***"),
    ("passwd: 0.91347261", "passwd: ***"),
    ("PGPASSWORD=0.91347261", "PGPASSWORD=***"),
    ("password_value=0.91347261", "password_value=***"),
    ("password_2=0.91347261", "password_2=***"),
    ("password: precision=0.9134726", "password: precis...4726"),
    ("--password 0.91347261", "--password ***"),
    ("docker login -p 0.91347261", "docker login -p ***"),
    # the name is an issued credential
    ("client_secret: 0.91347261", "client_secret: ***"),
    ("api_key: 0.91347261", "api_key: ***"),
    # not a number
    ("token: 0.9134.7261", "token: 0.9134.7261"),
    ("secret: 0.9134.7261", "secret: ***"),
    ("token: 0.91abcdef12", "token: ***"),
    ("token_recall=abcdefgh12345", "token_recall=***"),
    ("Token: session=0.9134726", "Token: ***"),
    # phone numbers
    ("+15551234567", "+155****4567"),
    ("+84912345678", "+849****5678"),
    ("call +4512345678", "call +451****5678"),
    ("+12345678", "+123****5678"),
    ("+15551234567 samples", "+155****4567 samples"),
    ("+12345678 sampled", "+123****5678 sampled"),
    ("+1234567 / +2345678", "+1****67 / +2****78"),
])
def test_masks_as_before(redact, text, expected):
    assert redact(text) == expected


@pytest.mark.parametrize(("name", "value", "expected"), [
    ("secret_recall", "0.9912345", True),
    ("tokenF1", "87", True),
    ("p95Latency.token", "1200", True),
    ("auth/num@token", "1200", True),
    ("discount_token", "1200", False),
    ("token", "0.9134.7261", False),
    ("token", "0.91abcdef12", False),
    ("token", "123456789", False),
    ("sshpass", "0.5", False),
    ("passwordValue", "0.5", False),
    ("secret_latency_p95", "0.5", True),
    ("token_p99", "1200", True),
    ("secretkey", "0.5", False),
    ("CLIENTSECRET", "0.5", False),
    ("-p", "0.5", False),
    ("clientSecret", "3.14159", False),
    ("token", "x=0.5", False),
    ("token", "count=" * 5000 + "1", False),
])
def test_is_measurement(name, value, expected):
    assert is_measurement(name, value) is expected
