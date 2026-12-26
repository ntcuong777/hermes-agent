"""Metrics and counts that only look secret, shown instead of masked.

The name-based passes of agent.redact mask ``secret_recall=0.99`` because the name holds a secret
word, and the phone pass masks the delta ``+12345678 samples`` for its digits. A value masked for
its own shape (a key prefix, a private key, a password in an address) never comes here.
"""

from __future__ import annotations

import re
from typing import Final

_METRIC_WORDS: Final = frozenset(
    "recall precision accuracy acc f1 auc auroc loss score rate ratio perplexity bleu rouge mean median std var "
    "min max p50 p90 p95 p99 count total num sum per limit budget usage used cost latency".split())
# A name that ends like this holds a password or an issued credential, never a metric. Matched against the
# last two words glued, so ``PGPASSWORD``, ``secretkey`` and ``client_secret`` count.
_CREDENTIAL_NAME_ENDINGS: Final = (
    "password", "passwords", "passwd", "passphrase", "passcode", "pass", "pwd", "pw", "key", "keys", "clientsecret")
_WORD_BREAK_RE: Final = re.compile(r"[^A-Za-z0-9]+|(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
# Fraction, exponent or percent: a metric unless the name is a password or an issued credential.
_FRACTION_RE: Final = re.compile(r"[+-]?(?:[0-9]+\.[0-9]+(?:[eE][+-]?[0-9]+)?|[0-9]+[eE][+-][0-9]+)%?|[+-]?[0-9]+%")
_WHOLE_NUMBER_RE: Final = re.compile(r"[+-]?[0-9]+")
# ``Token: precision=0.91``: the value of the outer name is itself a labelled number. One ``=`` only,
# which also bounds the recursion.
_LABELLED_VALUE_RE: Final = re.compile(r"(?P<label>[A-Za-z][A-Za-z0-9_.\-]*)=(?P<number>[^=]+)")
# The assignment passes take the sentence's comma or a wrapping quote into the value.
_TRAILING_PUNCTUATION: Final = ",;:.)]}\"'"
# Phone numbers with a country code run to 10 digits or more, so a longer number stays masked.
_MAX_DELTA_CHARS: Final = len("+123456789")
_COUNTED_AFTER_RE: Final = re.compile(
    r" (?:(?:samples|rows|tokens|examples|records|items|parameters|params|steps|bytes|words|files|documents"
    r"|points|pairs)(?![\w-])|/ [0-9])")


def is_measurement(name: str, value: str) -> bool:
    """True when ``value``, held under ``name``, is a metric or a count rather than a credential.

    ``name`` is the key or flag as written; ``value`` is unquoted. A name ending in a password word,
    ``key`` or ``client secret`` never holds a measurement.
    """
    if _names_a_credential(name):
        return False
    words = _words(name)
    number = value.rstrip(_TRAILING_PUNCTUATION)
    if _FRACTION_RE.fullmatch(number):
        return True
    if _WHOLE_NUMBER_RE.fullmatch(number):
        return not _METRIC_WORDS.isdisjoint(words)
    labelled = _LABELLED_VALUE_RE.fullmatch(number)
    return (labelled is not None and not _METRIC_WORDS.isdisjoint(_words(labelled["label"]))
            and is_measurement(labelled["label"], labelled["number"]))


def is_counted_delta(phone_match: re.Match[str]) -> bool:
    """True when a phone-shaped ``+digits`` match counts something: ``+12345678 samples``,
    ``+1234567 / 2345678``."""
    return (len(phone_match.group(0)) <= _MAX_DELTA_CHARS
            and _COUNTED_AFTER_RE.match(phone_match.string, phone_match.end()) is not None)


def _words(name: str) -> tuple[str, ...]:
    return tuple(word.lower() for word in _WORD_BREAK_RE.split(name) if word)


def _names_a_credential(name: str) -> bool:
    # ``password_2`` and ``passwordValue`` still hold the password; ``-p`` is ``docker login``'s.
    words = _words(name)
    stems = tuple(stem for word in words if (stem := word.rstrip("0123456789")) and stem != "value")
    return words[-1:] == ("p",) or "".join(stems[-2:]).endswith(_CREDENTIAL_NAME_ENDINGS)
