"""A systemd user unit another tool installed (Home Manager links it from the read-only Nix store).

Hermes regenerates its unit on every start and restart. Such a file cannot be written, so
``hermes gateway start`` and ``restart`` died with ``Read-only file system``.
"""
from __future__ import annotations

import os
from types import SimpleNamespace

import pytest

from hermes_cli import gateway as gw

pytestmark = [pytest.mark.platforms("linux"),
              pytest.mark.skipif(hasattr(os, "geteuid") and os.geteuid() == 0, reason="root can write every file")]

OTHER = "[Service]\nExecStart=/nix/store/x/bin/hermes gateway run --external-supervisor\n"


@pytest.fixture
def unit(tmp_path, monkeypatch):
    """The installed unit path, a link to a file nobody may write, and the ``systemctl`` calls made."""
    store = tmp_path / "store.service"
    store.write_text(OTHER, encoding="utf-8")
    store.chmod(0o444)
    path = tmp_path / "user" / "hermes-gateway.service"
    path.parent.mkdir()
    path.symlink_to(store)
    calls = []
    monkeypatch.setattr(gw, "get_systemd_unit_path", lambda system=False: path)
    monkeypatch.setattr(gw, "_select_systemd_scope", lambda system=False: False)
    monkeypatch.setattr(gw, "_preflight_user_systemd", lambda *a, **k: None)
    monkeypatch.setattr(gw, "_prepare_service_launcher", lambda *a, **k: calls.append("launcher"))
    monkeypatch.setattr(gw.gateway_service_owner, "refuse_service_write", lambda *a, **k: False)
    monkeypatch.setattr(gw, "generate_systemd_unit", lambda *a, **k: "[Service]\nExecStart=/own/hermes gateway run\n")
    monkeypatch.setattr(gw, "_run_systemctl", lambda args, **k: calls.append(args[0])
                        or SimpleNamespace(returncode=0, stdout="", stderr=""))
    return SimpleNamespace(path=path, calls=calls)


def test_start_starts_the_unit_as_it_is(unit):
    gw.systemd_start()
    assert unit.calls == ["start"]
    assert unit.path.is_symlink() and unit.path.read_text() == OTHER


def test_restart_restarts_the_unit_as_it_is(unit, monkeypatch):
    monkeypatch.setattr(gw.gateway_service_writes, "running_gateway_pid", lambda: None)
    monkeypatch.setattr(gw, "_systemd_main_pid", lambda **k: None)
    monkeypatch.setattr(gw, "_recover_pending_systemd_restart", lambda **k: False)
    monkeypatch.setattr(gw, "_wait_for_systemd_service_restart", lambda **k: True)
    gw.systemd_restart()
    assert "restart" in unit.calls and "launcher" not in unit.calls
    assert unit.path.is_symlink() and unit.path.read_text() == OTHER


def test_the_unit_is_never_called_outdated(unit):
    """``status`` tells the person to refresh an outdated unit; no command could refresh this one."""
    assert gw.systemd_unit_is_current(system=False) is True
    assert gw.refresh_systemd_unit_if_needed(system=False) is False
    assert unit.calls == []


@pytest.mark.parametrize("force", [False, True])
def test_install_says_the_unit_is_managed_elsewhere(unit, capsys, force):
    gw.systemd_install(force=force)
    assert str(unit.path) in capsys.readouterr().out
    assert unit.calls == []
    assert unit.path.is_symlink() and unit.path.read_text() == OTHER


def test_a_unit_hermes_can_write_is_still_refreshed(unit):
    unit.path.unlink()
    unit.path.write_text(OTHER, encoding="utf-8")
    assert gw.refresh_systemd_unit_if_needed(system=False) is True
    assert unit.calls == ["launcher", "daemon-reload"]
    assert "/own/hermes" in unit.path.read_text()
