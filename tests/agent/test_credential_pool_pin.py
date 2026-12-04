"""resolve_credential_pin: a pinned session is served by its entry or by nothing."""
from __future__ import annotations

from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch

from agent.credential_pool_selection import _pin_for


def entries(*ids):
    return [SimpleNamespace(id=i) for i in ids]


@contextmanager
def hook(results):
    with patch("hermes_cli.lifecycle.has_hook", return_value=True), \
            patch("hermes_cli.lifecycle.invoke_hook", return_value=results):
        yield


def test_without_a_consumer_the_hook_is_never_invoked():
    with patch("hermes_cli.lifecycle.has_hook", return_value=False), \
            patch("hermes_cli.lifecycle.invoke_hook") as invoke:
        pinned, kept = _pin_for("openai-codex", entries("a", "b"))
    assert pinned is None and [e.id for e in kept] == ["a", "b"]
    invoke.assert_not_called()


def test_no_pin_leaves_every_entry():
    with hook([None, 3]):
        pinned, kept = _pin_for("openai-codex", entries("a", "b"))
    assert pinned is None and [e.id for e in kept] == ["a", "b"]


def test_a_pin_keeps_only_its_entry():
    with hook(["b"]):
        pinned, kept = _pin_for("openai-codex", entries("a", "b"))
    assert pinned == "b" and [e.id for e in kept] == ["b"]


def test_an_unavailable_pin_leaves_nothing_never_another_account():
    with hook(["gone"]):
        pinned, kept = _pin_for("openai-codex", entries("a", "b"))
    assert pinned == "gone" and kept == []


def test_a_failing_hook_leaves_the_pool_unpinned():
    with patch("hermes_cli.lifecycle.has_hook", return_value=True), \
            patch("hermes_cli.lifecycle.invoke_hook", side_effect=RuntimeError("x")):
        pinned, kept = _pin_for("openai-codex", entries("a"))
    assert pinned is None and [e.id for e in kept] == ["a"]
