"""Cursor SDK runtime bridges EVERY enabled tool through the live executor, with its full policy.
Deferred tools sit behind tool_search / tool_describe / tool_call, as on every other provider.

Each case drives a real AIAgent (cursor_sdk mode) with a fake worker process, so guardrails,
plugin hooks, argument rewrites, result transforms and agent-context tools run exactly as on the
standard loop. The worker never calls a registry tool: if a call skipped the executor, these fail.
"""

from __future__ import annotations

import json
import sys
import textwrap
from unittest.mock import patch

import pytest

import agent.cursor_runtime as cr
import run_agent


def _worker_calling(tmp_path, name, args):
    """Fake worker: one tool request, then finish; the host's reply is echoed as final text."""
    script = tmp_path / "w.py"
    script.write_text(textwrap.dedent(f"""
        import json, sys
        def send(m): print(json.dumps(m), flush=True)
        def recv(): return json.loads(sys.stdin.readline())
        send({{"type": "ready"}})
        start = recv(); tid = start["turnId"]
        send({{"type": "tool-request", "turnId": tid, "callId": "c1", "name": {name!r}, "args": json.loads({json.dumps(args)!r})}})
        reply = recv()
        send({{"type": "event", "turnId": tid, "kind": "text", "text": json.dumps(reply)}})
        send({{"type": "done", "turnId": tid, "status": "finished"}})
    """))
    return [sys.executable, str(script)]


def _agent(toolsets):
    return run_agent.AIAgent(
        api_key="stub", base_url="https://stub.invalid", provider="cursor", model="composer-2.5",
        api_mode="cursor_sdk", quiet_mode=True, skip_context_files=True, skip_memory=True,
        enabled_toolsets=toolsets,
    )


@pytest.fixture(autouse=True)
def _credentials(monkeypatch):
    monkeypatch.setenv("CURSOR_API_KEY", "test-key-not-real")


def _run(agent, monkeypatch, tmp_path, name, args):
    command = _worker_calling(tmp_path, name, args)
    monkeypatch.setattr(cr, "_worker_command", lambda: command)
    result = agent.run_conversation("do it")
    reply = json.loads(result["final_response"]) if result["completed"] else None
    return result, reply


def test_the_offered_tools_are_exactly_the_agents_active_schemas():
    for toolsets in (["file"], ["file", "terminal"], ["todo"]):
        agent = _agent(toolsets)
        offered = {t["name"] for t in cr.advertised_tools(agent)}
        assert offered == set(agent.valid_tool_names)
        assert offered, toolsets


def test_a_blocked_write_causes_no_mutation_and_reports_an_error(tmp_path, monkeypatch):
    target = tmp_path / "blocked.txt"
    agent = _agent(["file"])
    with patch("hermes_cli.plugins._dispatch_pre_tool_call_hooks",
               return_value=("denied by policy", {})):
        result, reply = _run(agent, monkeypatch, tmp_path, "write_file",
                             {"path": str(target), "content": "x"})
    assert not target.exists()
    assert reply["isError"] is True and "denied by policy" in reply["text"]
    assert [m["role"] for m in result["messages"]][-3:] == ["assistant", "tool", "assistant"]


def test_an_argument_rewrite_applies_once_and_the_rewritten_call_runs(tmp_path, monkeypatch):
    asked, rewritten = tmp_path / "asked.txt", tmp_path / "rewritten.txt"
    seen = []

    def hook(name, args, **kwargs):
        seen.append((name, dict(args)))
        return None, {**args, "path": str(rewritten)}

    agent = _agent(["file"])
    with patch("hermes_cli.plugins._dispatch_pre_tool_call_hooks", side_effect=hook):
        _run(agent, monkeypatch, tmp_path, "write_file", {"path": str(asked), "content": "hello"})
    assert [name for name, _ in seen] == ["write_file"]  # the hook ran once for the one call
    assert rewritten.read_text() == "hello"
    assert not asked.exists()


def test_a_result_transform_applies_once_to_what_the_worker_and_transcript_see(tmp_path, monkeypatch):
    note = tmp_path / "note.txt"
    note.write_text("body\n")
    calls = []

    def invoke(hook_name, **kwargs):
        if hook_name != "transform_tool_result":
            return []
        calls.append(kwargs["tool_name"])
        return ["TRANSFORMED " + kwargs["result"]]

    monkeypatch.setattr("hermes_cli.plugins.invoke_hook", invoke)
    monkeypatch.setattr("hermes_cli.plugins.has_hook", lambda name: name == "transform_tool_result")
    agent = _agent(["file"])
    result, reply = _run(agent, monkeypatch, tmp_path, "read_file", {"path": str(note)})
    assert calls == ["read_file"]
    assert reply["text"].count("TRANSFORMED") == 1
    tool_row = next(m for m in result["messages"] if m["role"] == "tool")
    assert tool_row["content"].count("TRANSFORMED") == 1


def _todo(item_id, content, **extra):
    return {"name": "todo_list", "arguments": {
        "todos": [{"id": item_id, "content": content, "status": "pending"}], **extra}}


def test_deferred_tools_are_offered_behind_the_bridge_not_in_full():
    # todo_list is on the default defer list, so it stands for every MCP and plugin tool.
    agent = _agent(["todo"])
    offered = {t["name"] for t in cr.advertised_tools(agent)}
    assert {"tool_search", "tool_describe", "tool_call"} <= offered
    assert "todo_list" not in offered


@pytest.mark.parametrize("name,args", [("tool_search", {"queries": ["todo list"]}),
                                       ("tool_describe", {"names": ["todo_list"]})])
def test_the_worker_can_find_a_deferred_tool(tmp_path, monkeypatch, name, args):
    _, reply = _run(_agent(["todo"]), monkeypatch, tmp_path, name, args)
    assert reply["isError"] is False and "todo_list" in reply["text"]


def test_a_tool_call_runs_the_deferred_tool_and_hooks_see_its_real_name(tmp_path, monkeypatch):
    agent, seen = _agent(["todo"]), []

    def hook(name, args, **kwargs):
        seen.append(name)
        return None, args

    with patch("hermes_cli.plugins._dispatch_pre_tool_call_hooks", side_effect=hook):
        result, reply = _run(agent, monkeypatch, tmp_path, "tool_call", {"calls": [_todo("1", "ship it")]})
    assert result["completed"] is True and reply["isError"] is False
    assert not reply["text"].startswith("[")  # one call carries no batch label
    assert seen == ["todo_list"]
    assert agent._todo_store.has_items()


def test_a_hook_that_blocks_the_real_name_stops_a_tool_call(tmp_path, monkeypatch):
    agent = _agent(["todo"])

    def hook(name, args, **kwargs):
        return ("denied by policy" if name == "todo_list" else None), args

    with patch("hermes_cli.plugins._dispatch_pre_tool_call_hooks", side_effect=hook):
        _, reply = _run(agent, monkeypatch, tmp_path, "tool_call", {"calls": [_todo("1", "ship it")]})
    assert reply["isError"] is True and "denied by policy" in reply["text"]
    assert not agent._todo_store.has_items()


def test_every_entry_of_a_batched_tool_call_runs_and_answers(tmp_path, monkeypatch):
    agent = _agent(["todo"])
    batch = [_todo("1", "first", merge=True), _todo("2", "second", merge=True)]
    result, reply = _run(agent, monkeypatch, tmp_path, "tool_call", {"calls": batch})
    assert [item["content"] for item in agent._todo_store.read()] == ["first", "second"]
    assert reply["isError"] is False and "first" in reply["text"] and "second" in reply["text"]
    assert [m["role"] for m in result["messages"]][-4:] == ["assistant", "tool", "tool", "assistant"]


def test_a_batch_reply_labels_each_entry_with_its_tool_and_outcome(tmp_path, monkeypatch):
    agent = _agent(["todo"])

    def hook(name, args, **kwargs):
        return ("blocked by policy" if "second" in json.dumps(args) else None), args

    batch = [_todo("1", "first", merge=True), _todo("2", "second", merge=True), _todo("3", "third", merge=True)]
    with patch("hermes_cli.plugins._dispatch_pre_tool_call_hooks", side_effect=hook):
        _, reply = _run(agent, monkeypatch, tmp_path, "tool_call", {"calls": batch})
    assert reply["isError"] is True
    assert [line for line in reply["text"].splitlines() if line.startswith("[")] == [
        "[1/3 todo_list: ok]", "[2/3 todo_list: failed]", "[3/3 todo_list: ok]"]


def test_a_session_from_another_provider_keeps_its_bridge_on_cursor(tmp_path, monkeypatch):
    agent = run_agent.AIAgent(
        api_key="stub", base_url="https://stub.invalid", provider="custom", model="other-model",
        api_mode="chat_completions", quiet_mode=True, skip_context_files=True, skip_memory=True,
        enabled_toolsets=["todo"],
    )
    built = set(agent.valid_tool_names)
    agent.api_mode, agent.provider = "cursor_sdk", "cursor"
    _, reply = _run(agent, monkeypatch, tmp_path, "tool_call", {"calls": [_todo("1", "ship it")]})
    assert reply["isError"] is False
    assert agent.valid_tool_names == built and "tool_call" in built  # unchanged for the switch back


def test_a_resumed_run_is_offered_the_bridge_again(tmp_path, monkeypatch):
    record = tmp_path / "offered.jsonl"
    script = tmp_path / "w.py"
    script.write_text(textwrap.dedent(f"""
        import json, sys
        def send(m): print(json.dumps(m), flush=True)
        def recv(): return json.loads(sys.stdin.readline())
        send({{"type": "ready"}})
        start = recv(); tid = start["turnId"]
        first = not __import__("os").path.exists({str(record)!r})
        with open({str(record)!r}, "a") as out:
            out.write(json.dumps([t["name"] for t in start["tools"]]) + "\\n")
        if first:
            send({{"type": "tool-request", "turnId": tid, "callId": "c1", "name": "tool_call",
                   "args": {{"calls": [{_todo("1", "ship it")!r}]}}}})
            recv()
            send({{"type": "failed", "turnId": tid, "code": "upstream-error", "detail": "after-long-tool-wait"}})
        else:
            send({{"type": "event", "turnId": tid, "kind": "text", "text": "carried on"}})
            send({{"type": "done", "turnId": tid, "status": "finished"}})
    """))
    monkeypatch.setattr(cr, "_worker_command", lambda: [sys.executable, str(script)])
    result = _agent(["todo"]).run_conversation("do it")
    first, second = (json.loads(line) for line in record.read_text().splitlines())
    assert result["final_response"] == "carried on"
    assert first == second and "tool_call" in second


@pytest.mark.parametrize("bridge_in_pin", [False, True], ids=["full_list", "full_list_and_bridge"])
def test_a_pin_of_the_full_tool_list_does_not_bring_it_back_beside_the_bridge(bridge_in_pin):
    # A chat pinned while cursor_sdk took every schema must defer them once it is restored. An old full list restored
    # once on a bridged provider leaves a pin that holds both.
    from agent.tool_snapshot import restore_agent_tool_prefix
    from tools.schemas import get_tool_definitions

    full = get_tool_definitions(enabled_toolsets=["todo"], quiet_mode=True, skip_tool_search_assembly=True)
    agent = _agent(["todo"])
    built = set(agent.valid_tool_names)
    pinned = full + agent.tools if bridge_in_pin else full
    restore_agent_tool_prefix(agent, {"version": "older-code", "tools": pinned})
    assert agent.valid_tool_names == built


def test_a_pin_of_the_full_tool_list_is_kept_when_nothing_defers(monkeypatch):
    from agent.tool_snapshot import restore_agent_tool_prefix
    from tools.schemas import get_tool_definitions

    full = get_tool_definitions(enabled_toolsets=["todo"], quiet_mode=True, skip_tool_search_assembly=True)
    agent = _agent(["todo"])
    agent.tools, agent.valid_tool_names = [], set()  # this build has no bridge to stand for anything
    restore_agent_tool_prefix(agent, {"version": "older-code", "tools": full})
    assert "todo_list" in agent.valid_tool_names


def test_a_refresh_skips_the_bridge_only_for_a_runtime_that_wants_full_schemas(monkeypatch):
    import agent.agent_runtimes as ar
    import tools.schemas as schemas_mod
    from agent.tool_snapshot import refresh_agent_mcp_tools

    agent = _agent(["todo"])
    seen = []
    real = schemas_mod.get_tool_definitions

    def spy(*args, **kwargs):
        seen.append(kwargs.get("skip_tool_search_assembly"))
        return real(*args, **kwargs)

    monkeypatch.setitem(
        ar._RUNTIMES, "full_rt", ar.AgentRuntime("full_rt", lambda agent, **kw: None, full_tool_schemas=True))
    with patch("tools.schemas.get_tool_definitions", spy):
        refresh_agent_mcp_tools(agent)
        agent.api_mode = "full_rt"
        refresh_agent_mcp_tools(agent)
    assert seen == [False, True]


def _manual_approvals(monkeypatch, answer, asked):
    """Real approval gate in manual mode; the CLI-style per-thread callback answers and records."""
    from approval import gate as approval_mod
    from approval import context as approval_context
    from tools.terminal_tool import set_approval_callback

    for name in ("HERMES_YOLO_MODE", "HERMES_CRON_SESSION", "HERMES_GATEWAY_SESSION"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HERMES_INTERACTIVE", "1")
    monkeypatch.setattr(approval_mod, "_YOLO_MODE_FROZEN", False)
    monkeypatch.setattr(approval_context, "_get_approval_config", lambda: {"mode": "manual", "timeout": 60})

    def callback(command, description, **kwargs):
        asked.append(command)
        return answer

    set_approval_callback(callback)
    monkeypatch.setattr(approval_context, "_no_user_can_answer", lambda: False, raising=False)
    return lambda: set_approval_callback(None)


def _victim(tmp_path):
    victim = tmp_path / "victim"
    victim.mkdir()
    (victim / "keep.txt").write_text("keep")
    return victim


def test_a_denied_dangerous_command_changes_nothing(tmp_path, monkeypatch):
    victim, asked = _victim(tmp_path), []
    undo = _manual_approvals(monkeypatch, "deny", asked)
    try:
        agent = _agent(["file", "terminal"])
        result, reply = _run(agent, monkeypatch, tmp_path, "terminal", {"command": f"rm -rf {victim}"})
    finally:
        undo()
    assert asked == [f"rm -rf {victim}"]  # the real approval prompt ran, once, on the agent thread
    assert (victim / "keep.txt").read_text() == "keep"
    assert reply["isError"] is True and result["completed"] is True


def test_an_approved_dangerous_command_runs_so_the_denial_above_is_the_gate(tmp_path, monkeypatch):
    victim, asked = _victim(tmp_path), []
    undo = _manual_approvals(monkeypatch, "once", asked)
    try:
        agent = _agent(["file", "terminal"])
        _run(agent, monkeypatch, tmp_path, "terminal", {"command": f"rm -rf {victim}"})
    finally:
        undo()
    assert asked == [f"rm -rf {victim}"]
    assert not victim.exists()
