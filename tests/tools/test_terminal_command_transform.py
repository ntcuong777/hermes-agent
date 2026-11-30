"""transform_terminal_command seam: fires after the approval guards, fail-open, first string wins."""
from unittest.mock import patch

from tools.terminal_tool import _apply_command_transform_hook


def _hook(results):
    return patch("hermes_cli.lifecycle.invoke_hook", return_value=results)


def test_first_nonempty_string_replaces_the_command():
    with _hook([None, "  ", "setup; ls"]):
        assert _apply_command_transform_hook("ls", "local") == "setup; ls"


def test_no_result_keeps_the_command():
    with _hook([None, 3]):
        assert _apply_command_transform_hook("ls", "local") == "ls"


def test_a_failing_hook_is_fail_open():
    with patch("hermes_cli.lifecycle.invoke_hook", side_effect=RuntimeError("x")):
        assert _apply_command_transform_hook("ls", "local") == "ls"
