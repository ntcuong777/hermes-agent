"""A terminal command's inline KEY=VALUE secret never reaches the chat progress args or the TUI tool row."""
from agent.display import redact_tool_args_for_display

CMD = "env LANGFUSE_CS_SECRET_KEY=sk-lf-00000000-1111-2222-3333-444444444444 python x.py"


def test_lifecycle_payload_args_masked():
    from gateway.run_turn_progress import _tool_lifecycle_payload
    payload = _tool_lifecycle_payload("c1", "terminal", {"command": CMD})
    assert "sk-lf-0000" not in str(payload)


def test_tui_tool_start_args_masked(monkeypatch):
    out = redact_tool_args_for_display("terminal", {"command": CMD})
    assert "sk-lf-0000" not in out["command"]
