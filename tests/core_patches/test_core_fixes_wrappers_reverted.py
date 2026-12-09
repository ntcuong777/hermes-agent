"""The fork edits that the core-fixes plugin now applies as core patches stay out of core (spec 03).

The plugin (nix-darwin hermes/plugins/core-fixes, cw_*.py) wraps these upstream functions through
the core-patch registry; .github/core-patch-pins.json pins each one's fingerprint. Re-adding an
edit here would make it apply twice (the plugin skips a fix it finds in core, so the edit would
silently win). If a test fails after an upstream merge, upstream now carries the fix: drop the
patch from the plugin instead of keeping both.
"""

from __future__ import annotations

import hashlib
import importlib
import inspect
import subprocess
from pathlib import Path

import pytest

# agent/tool_executor.py is not byte-identical to upstream: spec 04 (hooks) keeps one fork line in
# _budget_for_agent. The test checks that restoring upstream's line makes the file upstream's blob.
TOOL_EXECUTOR_HOOK_LINE = (
    '        return __import__("tools.tool_result_limits").tool_result_limits.apply_budget_limits('
    "budget_for_context_window(int(ctx) if ctx else None), int(ctx) if ctx else None)"
    "  # fork: resolve_tool_result_limits hook"
)
TOOL_EXECUTOR_UPSTREAM_LINE = "        return budget_for_context_window(int(ctx) if ctx else None)"
# 2026-11-18 upstream sync to 0.22.5 (reason: upstream sync to 0.22.5); was 20f057249ce3c28af48f4da6298f62d500fa9f38.
# 2026-11-27 upstream sync to 0.23.4 (reason: upstream sync to 0.23.4); was 55cbaae263b4297a8b3676b546f35919155fcb5f.
# 2026-12-03 upstream sync to 90f5ed2c426; was bcc8a4b1906739f0a2903a960c886e2171cb5dfe.
# 2026-12-09 upstream sync to 84447581ed3; was e4bf7a4a88e1a65fd3ae3f8ce2bba706f8ec5ae7.
TOOL_EXECUTOR_UPSTREAM_BLOB = "e94cc397f6688253036b3d2935c7e59bc5f405b1"  # git rev-parse refs/heads/main:agent/tool_executor.py


def _module(name: str):
    return importlib.import_module(name)


def test_checkpoint_stale_lock_is_not_in_core():
    # 2026-11-18 upstream sync to 0.22.5: tools/checkpoint_manager.py moved to agent/checkpoints/manager.py.
    assert not hasattr(_module("agent.checkpoints.manager"), "_clear_stale_store_lock")


def test_tmux_passthrough_is_not_in_core():
    assert not hasattr(_module("hermes_cli.terminal_notify"), "tmux_passthrough")


def test_deferred_tool_hint_is_not_in_core():
    assert not hasattr(_module("agent.turn_tool_validation"), "deferred_tool_names_for_errors")
    params = inspect.signature(_module("agent.conversation_loop")._invalid_tool_name_error_content).parameters
    assert list(params) == ["name", "valid_tool_names"]


def test_cron_external_interpreter_is_not_in_core():
    source = inspect.getsource(inspect.unwrap(_module("cron.scheduler_script")._posix_cron_script_argv))
    assert "updateMechanism" not in source


def test_edit_diff_host_backend_is_not_in_core():
    assert not hasattr(_module("agent.display"), "_edits_land_on_this_host")


def test_patch_mode_targets_handled_natively_by_upstream():
    # Upstream 90f5ed2c426 switched _extract_file_mutation_targets to patch_shape(args),
    # which returns [path] natively when no V4A body is present; core-fixes dropped patch-mode-targets.
    core = inspect.unwrap(_module("agent.tool_dispatch_helpers")._extract_file_mutation_targets)
    assert core("patch", {"mode": "patch", "path": "x.rs"}) == ["x.rs"]


def test_sandbox_tool_names_is_not_in_core():
    assert not hasattr(_module("agent.tool_executor"), "sandbox_tool_names")


def test_tool_executor_is_upstream_except_the_spec_04_hook():
    data = Path(_module("agent.tool_executor").__file__).read_bytes()
    text = data.decode("utf-8")
    assert "sandbox_tool_names" not in text
    assert text.count(TOOL_EXECUTOR_HOOK_LINE) == 1
    restored = text.replace(TOOL_EXECUTOR_HOOK_LINE, TOOL_EXECUTOR_UPSTREAM_LINE).encode("utf-8")
    blob = hashlib.sha1(b"blob %d\x00" % len(restored) + restored).hexdigest()
    assert blob == TOOL_EXECUTOR_UPSTREAM_BLOB


# Upstream blob ids (git rev-parse <upstream>:<path>) of the files the core-fixes wrappers patch
# back: the reverted fork edits must leave these byte-identical to upstream.
# 2026-11-18 upstream sync to 0.22.5 (reason: upstream sync to 0.22.5): the four changed files
# and the checkpoint module (now agent/checkpoints/manager.py) carry the 0.22.5 blobs; the other
# three are unchanged upstream. The fork's merged files were checked byte-identical to upstream.
# 2026-11-27 upstream sync to 0.23.4 (reason: upstream sync to 0.23.4): manager.py, terminal_notify.py,
# turn_tool_round.py and agent_runtime_helpers.py changed upstream and carry the 0.23.4 blobs (the fork's
# merged files are byte-identical to upstream again); the other four are unchanged.
# 2026-12-03 upstream sync to 90f5ed2c426: manager.py, terminal_notify.py, scheduler_script.py,
# display.py, tool_dispatch_helpers.py, and agent_runtime_helpers.py updated to origin/main blobs
# (all verified byte-identical to origin/main).
# 2026-12-09 upstream sync to 84447581ed3: the six reverted files below re-pinned to main's blobs (byte-identical).
REVERTED_FILES_UPSTREAM_BLOBS = (
    ("agent/checkpoints/manager.py", "d013cb6ba7bb08163cb5681fe8d0f0e743ae0320"),
    ("hermes_cli/terminal_notify.py", "83c9430096682233376e2a6d29a1418174695a6d"),
    ("agent/turn_tool_round.py", "8b41d40710c57e321d41fdf33ff2b51ecf06e02b"),
    ("agent/turn_tool_validation.py", "dba5fe975da313d76ff49c20f05cbce5bc98081d"),
    ("cron/scheduler_script.py", "f238f6c0c5bdd9795fb3deb16cecc8e0cf20c780"),
    ("agent/display.py", "4476767aef008765c9446fc09ba76c4cce9e7de9"),
    ("agent/tool_dispatch_helpers.py", "c7a5e0dc2ca4878f9b2ab243f532a5ee567da0a4"),
    ("agent/agent_runtime_helpers.py", "5bea8192c49874f5bc70faee5e91a6c2213358ee"),
)


@pytest.mark.parametrize("path, upstream_blob", REVERTED_FILES_UPSTREAM_BLOBS)
def test_the_reverted_files_are_byte_identical_to_upstream(path, upstream_blob):
    repo_root = Path(__file__).resolve().parents[2]
    working_blob = subprocess.run(
        ["git", "hash-object", path], cwd=repo_root, capture_output=True, text=True, check=True,
    ).stdout.strip()
    assert working_blob == upstream_blob
