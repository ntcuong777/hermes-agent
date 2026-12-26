"""Seam of agent.redact: which values under a secret-like name are measurements, to be shown.

Neutral here: nothing is a measurement, so every such value stays masked. A plugin replaces these functions
through ``ctx.register_core_patch`` (``redaction-hardening``: ``secret_recall=0.99`` is a metric). Core asks only
about values it would mask for their name or for looking like a phone number, never about one masked for its own
shape (a key prefix, a private key, a password in an address).
"""

from __future__ import annotations

import re


def is_measurement(name: str, value: str) -> bool:
    """Whether ``value``, held under ``name``, is a metric or a count rather than a credential.

    ``name`` is the key or flag as written; ``value`` is unquoted.
    """
    return False


def is_counted_delta(phone_match: re.Match[str]) -> bool:
    """Whether a phone-shaped ``+digits`` match counts something: ``+12345678 samples``."""
    return False
