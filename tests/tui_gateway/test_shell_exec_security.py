"""Security-boundary regressions for the TUI ``shell.exec`` RPC."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess

from agent import redact
from tui_gateway import server


def test_shell_exec_scrubs_child_env_and_force_redacts_rpc_output(monkeypatch):
    secret = "sk-shell-exec-secret-1234567890"
    captured = {}

    def fake_run(command, **kwargs):
        captured.update(kwargs)
        return subprocess.CompletedProcess(
            command,
            0,
            stdout=f"visible\n{secret}\n",
            stderr=f"diagnostic {secret}",
        )

    monkeypatch.setenv("OPENROUTER_API_KEY", secret)
    monkeypatch.setattr(redact, "_REDACT_ENABLED", False)
    monkeypatch.setattr(server.subprocess, "run", fake_run)

    response = server.handle_request(
        {"id": "security", "method": "shell.exec", "params": {"command": "echo safe"}}
    )

    assert "OPENROUTER_API_KEY" not in captured["env"]
    assert secret not in response["result"]["stdout"]
    assert secret not in response["result"]["stderr"]
    assert "visible" in response["result"]["stdout"]


def test_shell_exec_refuses_a_command_the_operator_denied(monkeypatch):
    """The in-process backend (no session authority) applies ``approvals.deny`` too."""
    ran = []
    (Path(os.environ["HERMES_HOME"]) / "config.yaml").write_text("approvals:\n  deny:\n    - 'touch *'\n")
    monkeypatch.setattr(server.subprocess, "run", lambda command, **kwargs: ran.append(command))

    response = server.handle_request(
        {"id": "deny", "method": "shell.exec", "params": {"command": "touch marker"}}
    )

    assert response["error"]["code"] == 4005, response
    assert "approvals.deny" in response["error"]["message"]
    assert not ran


def test_shell_exec_reads_the_named_profiles_deny_rules(tmp_path, monkeypatch):
    """A request for another profile is judged by that profile's rules, not the launch one's."""
    ran = []
    (tmp_path / "config.yaml").write_text("approvals:\n  deny:\n    - 'touch *'\n")
    monkeypatch.setattr(server, "_profile_home", lambda profile: tmp_path)
    monkeypatch.setattr(server.subprocess, "run", lambda command, **kwargs: ran.append(command))

    response = server.handle_request(
        {"id": "deny", "method": "shell.exec", "params": {"command": "touch marker", "profile": "other"}}
    )

    assert response["error"]["code"] == 4005, response
    assert not ran
