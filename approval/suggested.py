"""The suggested approval choice: one validator and one carrier for the card that renders it.

A plugin may name one of once, session or always as the SUGGESTED answer of one approval ask
(``"suggested"`` on a ``pre_tool_call`` approve verdict, or the ``suggested`` keyword of
``request_tool_approval``). It rides like ``yolo_exempt``: verdict, then gate approval data, then each card.

It is a highlight and nothing else. It never answers for the person, never reorders or renumbers the
buttons, and never changes what is offered: a timeout, Esc or an empty room still deny. ``valid_suggested``
is the only place that decides whether a suggestion stands; every carrier and surface asks it with the
choices that surface really offers, so an invalid value, ``deny``, or a choice that is not offered (smart
denied, one-shot, MCP deny-only) is dropped and the card is as it was without the field.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Final, Optional

SUGGESTABLE: Final[tuple[str, ...]] = ("once", "session", "always")


def valid_suggested(value: Any, offered: Iterable[str]) -> Optional[str]:
    """``value`` when it is exactly once, session or always AND one of ``offered``; else ``None``."""
    return value if isinstance(value, str) and value in SUGGESTABLE and value in tuple(offered) else None


_CARD_SUGGESTION: ContextVar[Optional[str]] = ContextVar("approval_card_suggestion", default=None)


@contextmanager
def card_suggestion(value: Optional[str]) -> Iterator[None]:
    """Carry a validated suggestion to the platform card built inside this scope.

    ``BasePlatformAdapter.send_exec_approval`` opens it around ``_send_exec_approval_prompt``. A card whose
    buttons are fixed classes (Discord) reads ``current_card_suggestion`` while it is built, so the patched
    ``_send_exec_approval_prompt`` of a plugin keeps its exact text."""
    token = _CARD_SUGGESTION.set(value)
    try:
        yield
    finally:
        _CARD_SUGGESTION.reset(token)


def current_card_suggestion() -> Optional[str]:
    return _CARD_SUGGESTION.get()
