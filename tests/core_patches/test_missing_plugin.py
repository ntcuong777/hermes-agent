"""The startup check for a removed lane feature whose serving plugin is not loaded (hermes_cli/core_patches_missing.py).

The plugins' own side (their sources serve each id) lives in the nix-darwin repo's plugin suites."""

from __future__ import annotations

import dataclasses
import logging
from types import SimpleNamespace

import pytest

from gateway import session_lane_features as features
from hermes_cli import core_patches_missing as missing
from hermes_cli import core_patches_policy as policy


def _loaded(name, *, enabled=True, error=None):
    return SimpleNamespace(manifest=SimpleNamespace(name=name), enabled=enabled, error=error)


def _manager(*plugins):
    return SimpleNamespace(_plugins={name: _loaded(name) for name in plugins})


ALL_THREE = ("viewer-sync", "chat-workspaces", "config-seams")
RETIRED = {"diagnostics", "forward", "gates", "model", "repaint", "rescue", "residue", "wake"}
VIEWER = {"viewer-sync": ["pills", "settle"]}
OTHERS = {"chat-workspaces": ["workspace-seed", "workspace-slash", "workspaces"], "config-seams": ["p27"]}


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    monkeypatch.setattr(missing, "_ANNOUNCED", [None])
    notices = []
    from hermes_cli import core_patches_report as report
    monkeypatch.setattr(report, "notify_missing_plugins", lambda lines: notices.append(list(lines)))
    return SimpleNamespace(notices=notices)


def test_the_plugin_absent_logs_one_error_and_sends_one_notice(caplog, _fresh):
    caplog.set_level(logging.ERROR, logger="hermes_cli.core_patches")
    first = missing.report_missing_plugins([], [])
    again = missing.report_missing_plugins([], [])
    assert first == {**VIEWER, **OTHERS} and again == first
    errors = [r for r in caplog.records if r.levelno == logging.ERROR and "lane features are not served" in r.getMessage()]
    assert len(errors) == 1
    message = errors[0].getMessage()
    assert "viewer-sync" in message and "pills" in message and "p27" in message and "workspaces" in message
    assert "lane-mirror" not in message and not [name for name in RETIRED if name in message]
    assert len(_fresh.notices) == 1
    assert any(line.startswith("viewer-sync is not loaded") for line in _fresh.notices[0])


def test_the_plugins_loaded_is_silent(caplog, _fresh):
    caplog.set_level(logging.ERROR, logger="hermes_cli.core_patches")
    gap = missing.report_missing_plugins([], [_manager(*ALL_THREE)])
    assert gap == {}
    assert not [r for r in caplog.records if "lane features are not served" in r.getMessage()]
    assert _fresh.notices == []


def test_an_old_core_with_nothing_removed_is_silent(monkeypatch, _fresh):
    monkeypatch.setattr(features, "REMOVED_FROM_CORE", frozenset())
    assert missing.report_missing_plugins([], []) == {}
    assert _fresh.notices == []


def test_a_notifier_that_fails_never_raises_and_the_log_line_stays(monkeypatch, caplog):
    from hermes_cli import core_patches_report as report

    def boom(lines):
        raise RuntimeError("notifier broke")
    monkeypatch.setattr(report, "notify_missing_plugins", boom)
    caplog.set_level(logging.ERROR, logger="hermes_cli.core_patches")
    assert set(missing.report_missing_plugins([], [])) == set(ALL_THREE)
    assert [r for r in caplog.records if "lane features are not served" in r.getMessage()]


def test_the_switch_silences_it(monkeypatch, _fresh):
    base = policy.load_settings
    monkeypatch.setattr(policy, "load_settings", lambda: dataclasses.replace(base(), warn_missing_plugin=False))
    assert missing.report_missing_plugins([], []) == {}
    assert _fresh.notices == []


def test_discovery_still_running_is_silent(_fresh):
    assert missing.report_missing_plugins([], [], timed_out=True) == {}
    assert _fresh.notices == []


@pytest.mark.parametrize("plugins", [
    pytest.param([], id="the viewer plugin is not there"),
    pytest.param([_loaded("lane-mirror")], id="only the retired mirror plugin is there"),
    pytest.param([_loaded("viewer-sync", enabled=False)], id="the viewer plugin is disabled"),
    pytest.param([_loaded("viewer-sync", error="boom")], id="the viewer plugin failed to load"),
])
def test_what_the_viewer_plugin_serves_is_missing_without_it(plugins):
    others = _manager("chat-workspaces", "config-seams")
    held = SimpleNamespace(_plugins={plugin.manifest.name: plugin for plugin in plugins})
    gap = missing.missing_by_plugin([], [others, held], features.REMOVED_FROM_CORE, features.SERVED_BY)
    assert gap == VIEWER


def test_an_ungranted_plugin_counts_as_missing(_fresh):
    record = SimpleNamespace(spec=SimpleNamespace(plugin_id="viewer-sync"), status="skipped-no-grant")
    gap = missing.missing_by_plugin([record], [_manager(*ALL_THREE)], features.REMOVED_FROM_CORE, features.SERVED_BY)
    assert gap == VIEWER


def test_a_core_that_removed_only_retired_features_is_silent(monkeypatch, caplog, _fresh):
    monkeypatch.setattr(features, "REMOVED_FROM_CORE", frozenset(RETIRED))
    caplog.set_level(logging.ERROR, logger="hermes_cli.core_patches")
    assert missing.report_missing_plugins([], []) == {}
    assert not caplog.records and _fresh.notices == []


def test_the_switch_parses_with_default_on():
    assert policy.parse_settings({}).warn_missing_plugin is True
    assert policy.parse_settings({"warn_missing_plugin": False}).warn_missing_plugin is False
    assert policy.parse_settings({"warn_missing_plugin": "no"}).warn_missing_plugin is True


def test_every_removed_feature_names_its_plugin_or_is_retired():
    assert set(features.REMOVED_FROM_CORE) == set(features.SERVED_BY)
    assert {name for name, plugin in features.SERVED_BY.items() if plugin is None} == RETIRED
    assert {plugin for plugin in features.SERVED_BY.values() if plugin} == set(ALL_THREE)
