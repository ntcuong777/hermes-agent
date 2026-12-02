"""Cursor SDK runtime: hand the whole turn to a Node worker that owns the model loop.

Hermes keeps everything else. The worker (hermes/cursor-runtime/worker-main.ts) speaks a line protocol
over stdio; its pipe is the tool bridge. Each model tool call arrives as a ``tool-request`` and runs
through ``agent._execute_tool_calls`` (guardrails, approvals, middleware, transforms, persistence), so
the worker never touches a Hermes registry tool and has no native tools (MCP-only SDK options).
No fallback: any failure ends the turn with an error.
"""

from __future__ import annotations

import json
import logging
import re
import os
import queue
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Optional

from agent.codex_runtime import (
    _call_guarded,
    _codex_developer_instructions,
    _consume_user_interrupt,
    _turn_result,
)
from agent.codex_runtime_history_seed import _text_of, render_history_seed
from agent.cursor_usage import record_usage
from agent.message_metadata import append_message
from agent.turn_tool_round import stage_tool_call_message

logger = logging.getLogger(__name__)

CURSOR_SDK_API_MODE = "cursor_sdk"
MAX_WORKER_LINE_CHARS = 1024 * 1024
_POLL_SECONDS = 0.2
_CANCEL_GRACE_SECONDS = 5.0
_DEFAULT_TURN_TIMEOUT_SECONDS = 1800.0
_DEFAULT_STALL_TIMEOUT_SECONDS = 300.0
_WORKER_ENV_ALLOWLIST = (
    "PATH",
    "LANG",
    "TMPDIR",
    "SSL_CERT_FILE",
    "NIX_SSL_CERT_FILE",
    "NODE_EXTRA_CA_CERTS",
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "NO_PROXY",
    "http_proxy",
    "https_proxy",
    "no_proxy",
)


# The worker's `detail` for a code-less backend failure after a host tool made the run wait (worker.ts).
_LONG_WAIT_DETAIL = "after-long-tool-wait"
_RESUME_NOTE = (
    "The connection to the model backend dropped while a tool was waiting for the person. "
    "Every tool call above already ran and its result is final; do not repeat them. "
    "Carry on from the last tool result and finish the person's request."
)


class CursorRuntimeError(RuntimeError):
    """A configuration or worker failure; the message never carries credentials or SDK text."""


def run_cursor_sdk_turn(
    agent,
    *,
    user_message: Any,
    original_user_message: Any,
    messages: list[dict[str, Any]],
    effective_task_id: str,
    should_review_memory: bool = False,
) -> dict[str, Any]:
    """Run one Hermes turn on the Cursor SDK worker; returns the chat_completions result shape.
    The user message is ALREADY in ``messages`` — never append it again."""
    try:
        api_key = _require_api_key()
        command = _worker_command()
    except CursorRuntimeError as exc:
        return _failed_result(agent, messages, str(exc))
    with tempfile.TemporaryDirectory(prefix="hermes-cursor-") as scratch:
        try:
            worker = _Worker(command, _worker_env(api_key, scratch), scratch)
        except OSError:
            return _failed_result(agent, messages, "Cursor worker could not start")
        with worker:
            turn = _Turn(agent, worker, messages, effective_task_id)
            _ensure_full_tool_surface(agent)
            outcome = turn.run(
                _start_message(agent, user_message, messages, advertised_tools(agent))
            )
        # A run the backend dropped after a long wait on a person (a clarify left for minutes) is resumed
        # once on a fresh worker: the tool call and its answer are durable rows, so the new run sees them.
        if outcome.resumable and turn.tool_calls > 0:
            logger.warning("cursor turn dropped after a long tool wait; resuming once")
            try:
                retry = _Worker(command, _worker_env(api_key, scratch), scratch)
            except OSError:
                retry = None
            if retry is not None:
                with retry:
                    again = _Turn(agent, retry, messages, effective_task_id)
                    again.tool_calls = turn.tool_calls
                    again.text_parts = turn.text_parts
                    again.thinking_parts = turn.thinking_parts
                    outcome = again.run(
                        _start_message(
                            agent, _RESUME_NOTE, messages, advertised_tools(agent)
                        )
                    )
                    outcome.resumable = False
                    turn = again
    return _finish(
        agent, turn, outcome, messages, original_user_message, should_review_memory
    )


def _ensure_full_tool_surface(agent) -> None:
    """Rebuild ``agent.tools`` when it carries the tool_search bridge.

    The worker declares exactly the advertised tools, and any call to another name stops the turn as a
    native tool (``worker.ts`` isNativeCall). A session that began on another provider and switched to
    Cursor keeps the bridged tool list it was built with (``switch_model`` does not rebuild it), so the
    plugin tools the prompts name (``request_permission``, ``env_names``) were deferred and unreachable.
    The runtime declared ``full_tool_schemas`` for this reason; this keeps that true after a switch.
    """
    from tools.tool_search import is_bridge_tool

    names = getattr(agent, "valid_tool_names", None) or set()
    if not any(is_bridge_tool(name) for name in names):
        return
    from tools.mcp_tool_agent import refresh_agent_mcp_tools

    refresh_agent_mcp_tools(agent, preserve_prefix=False)
    if any(is_bridge_tool(name) for name in agent.valid_tool_names or ()):
        # preserve-and-carry kept a bridge entry: drop it so the model is never pointed at deferred names.
        agent.tools = [
            t for t in agent.tools if not is_bridge_tool((t.get("function") or {}).get("name", ""))
        ]
        agent.valid_tool_names = {n for n in agent.valid_tool_names if not is_bridge_tool(n)}


def advertised_tools(agent) -> list[dict[str, Any]]:
    """Wire descriptors for exactly the tools the live agent has enabled this turn (its active schemas), under the
    names a ``transform_request_tools`` plugin shows the model (``tool-names``); a call comes back through
    ``_resolve_shown_call``."""
    valid = getattr(agent, "valid_tool_names", None) or set()
    enabled = [
        t
        for t in getattr(agent, "tools", None) or []
        if t.get("type") == "function" and t["function"]["name"] in valid
    ]
    from agent.chat_completion_helpers import _apply_request_tools_hook

    functions = [
        t["function"]
        for t in _apply_request_tools_hook(agent, enabled)
        if t.get("type") == "function"
    ]
    return [
        {
            "name": f["name"],
            "description": f.get("description") or "",
            "inputSchema": f.get("parameters") or {"type": "object"},
        }
        for f in functions
    ]


def _resolve_shown_call(agent, name: Any, args: dict[str, Any]) -> tuple[Any, dict[str, Any]]:
    """The real Hermes call for a name the model was shown (``resolve_tool_call`` seam); the call as sent when no
    plugin maps it. Fail-open."""
    try:
        from hermes_cli.lifecycle import invoke_hook

        results = invoke_hook(
            "resolve_tool_call", name=name, arguments=json.dumps(args),
            valid_names=set(getattr(agent, "valid_tool_names", None) or ()),
        )
    except Exception:
        logger.debug("resolve_tool_call hook failed", exc_info=True)
        return name, args
    for r in results:
        if isinstance(r, dict) and r.get("name") in (getattr(agent, "valid_tool_names", None) or ()):
            try:
                mapped = json.loads(r["arguments"]) if isinstance(r.get("arguments"), str) else args
            except ValueError:
                mapped = args
            return r["name"], mapped if isinstance(mapped, dict) else args
    return name, args


def _require_api_key() -> str:
    key = os.environ.get("CURSOR_API_KEY", "").strip()
    if not key:
        raise CursorRuntimeError(
            "CURSOR_API_KEY is not set; the Cursor SDK runtime cannot start"
        )
    return key


def _worker_command() -> list[str]:
    """Packaged wrapper (HERMES_CURSOR_WORKER or cursor.worker) first; else a source checkout run with Node."""
    from hermes_cli.config import load_config

    cfg = load_config().get("cursor") or {}
    worker = os.environ.get("HERMES_CURSOR_WORKER") or cfg.get("worker")  # health: allow HX002 -- the nix packaging injects the packaged worker (sessionVariables / gateway unit) and cannot write each profile's config.yaml; cursor.worker stays the manual path
    if worker:
        return [str(worker)]
    runtime_dir = os.environ.get("HERMES_CURSOR_RUNTIME_DIR") or cfg.get("runtime_dir")  # health: allow HX002 -- same packaging injection for the source-checkout runtime dir
    if not runtime_dir:
        raise CursorRuntimeError(
            "Cursor worker not configured: set HERMES_CURSOR_WORKER (or cursor.worker), "
            "or cursor.runtime_dir for a source checkout"
        )
    from hermes_constants import find_node_executable
    node = cfg.get("node") or find_node_executable("node") or "node"
    return [str(node), str(Path(str(runtime_dir)) / "worker-main.ts")]


def _worker_env(api_key: str, scratch: str) -> dict[str, str]:
    """Restrictive environment: no inherited secrets, an empty HOME so no ambient Cursor settings load."""
    home = os.path.join(scratch, "home")
    os.makedirs(home, exist_ok=True)
    base = {
        name: os.environ[name] for name in _WORKER_ENV_ALLOWLIST if name in os.environ
    }
    return {
        **base,
        "CURSOR_API_KEY": api_key,
        "HOME": home,
        "XDG_CONFIG_HOME": home,
        "XDG_CACHE_HOME": home,
    }


def _start_message(
    agent,
    user_message: Any,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
) -> dict[str, Any]:
    effort = _effort(agent)
    return {
        "type": "start",
        "turnId": uuid.uuid4().hex,
        "model": str(getattr(agent, "model", "") or ""),
        "prompt": _prompt(agent, user_message, messages),
        "tools": tools,
        **({"effort": effort} if effort else {}),
    }


def _effort(agent) -> Optional[str]:
    """Only an explicit Hermes reasoning setting is sent; the worker checks it against the catalog."""
    config = getattr(agent, "reasoning_config", None)
    if not isinstance(config, dict):
        return None
    if config.get("enabled") is False:
        return "none"
    effort = config.get("effort")
    return str(effort).strip().lower() if effort else None


def _prompt(agent, user_message: Any, messages: list[dict[str, Any]]) -> str:
    """System prompt, transformed history as already-happened context, then the current user turn."""
    parts = [
        _codex_developer_instructions(agent),
        render_history_seed(messages),
        f"[USER]\n{_text_of(user_message)}",
    ]
    return "\n\n".join(part for part in parts if part)


class _Worker:
    """One worker process. Reader thread turns stdout lines into queue items; stderr is discarded
    because SDK diagnostics may carry secrets."""

    def __init__(self, command: list[str], env: dict[str, str], cwd: str) -> None:
        self._proc = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            bufsize=1,
            env=env,
            cwd=cwd,
        )
        self.inbox: queue.Queue = queue.Queue()
        self._reader = threading.Thread(target=self._read, daemon=True)
        self._reader.start()

    def __enter__(self) -> _Worker:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def send(self, message: dict[str, Any]) -> bool:
        try:
            self._proc.stdin.write(json.dumps(message) + "\n")
            self._proc.stdin.flush()
            return True
        except (OSError, ValueError):
            return False

    def close(self) -> None:
        with _suppressed(OSError, ValueError):
            self._proc.stdin.close()
        if self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=_CANCEL_GRACE_SECONDS)
            except subprocess.TimeoutExpired:
                self._proc.kill()
                self._proc.wait()

    def _read(self) -> None:
        for line in iter(
            lambda: self._proc.stdout.readline(MAX_WORKER_LINE_CHARS + 1), ""
        ):
            if len(line) > MAX_WORKER_LINE_CHARS:
                self.inbox.put(
                    {"type": "failed", "code": "oversized-message", "turnId": None}
                )
                break
            parsed = _parse_line(line)
            if parsed is not None:
                self.inbox.put(parsed)
        self.inbox.put(None)  # EOF


def _parse_line(line: str) -> Optional[dict[str, Any]]:
    try:
        value = json.loads(line)
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


class _suppressed:
    def __init__(self, *types: type[BaseException]) -> None:
        self._types = types

    def __enter__(self) -> None:
        return None

    def __exit__(self, exc_type, exc, tb) -> bool:
        return exc_type is not None and issubclass(exc_type, self._types)


class _Outcome:
    """Terminal state of one worker turn. ``error`` is a fixed-vocabulary label, never SDK text."""

    def __init__(
        self,
        status: str,
        error: Optional[str] = None,
        usage: Any = None,
        resumable: bool = False,
    ) -> None:
        self.status = status
        self.error = error
        self.usage = usage
        # The backend dropped a run that a host tool (a clarify) had kept waiting a long time. The tool
        # rows are already durable, so a fresh run can pick up from them.
        self.resumable = resumable


class _Turn:
    def __init__(
        self, agent, worker: _Worker, messages: list[dict[str, Any]], task_id: str
    ) -> None:
        self.agent, self.worker, self.messages, self.task_id = (
            agent,
            worker,
            messages,
            task_id,
        )
        self.turn_id = ""
        self.text_parts: list[str] = []
        self.thinking_parts: list[str] = []
        self.tool_calls = 0
        self.final_text = ""
        self.seen_calls: set[Any] = set()
        self.spinner_on = False
        self.last_rx = 0.0
        self.deadline = 0.0

    def run(self, start: dict[str, Any]) -> _Outcome:
        self.turn_id = start["turnId"]
        if not self.worker.send(start):
            return _Outcome("error", "worker did not accept the turn")
        self.last_rx = time.monotonic()
        # The deadline bounds the worker's run: host-side tool and approval time is added back in _step.
        self.deadline = time.monotonic() + _turn_timeout()
        stall = _stall_timeout()
        while True:
            if getattr(self.agent, "_interrupt_requested", False):
                return self._cancel()
            now = time.monotonic()
            if now > self.deadline:
                self._cancel()
                return _Outcome("error", "turn deadline exceeded")
            if stall and now - self.last_rx > stall:
                # The SDK streams events, so this silence is a wedged upstream run, not a slow one.
                self._cancel()
                return _Outcome(
                    "error",
                    f"the worker went silent for {int(stall)}s — the run stalled; "
                    "retry, or pick another model with /model",
                )
            outcome = self._step()
            if outcome is not None:
                return outcome

    def _step(self) -> Optional[_Outcome]:
        try:
            message = self.worker.inbox.get(timeout=_POLL_SECONDS)
        except queue.Empty:
            return None
        if message is None:
            return _Outcome("error", "worker exited before finishing the turn")
        self.last_rx = time.monotonic()
        if message.get("type") == "ready" or message.get("turnId") not in (
            self.turn_id,
            None,
        ):
            return None
        started = time.monotonic()
        outcome = self._dispatch(message)
        # Dispatch can run a tool (and wait on an approval) while the worker sits idle on our reply;
        # that is host time, not worker silence or run time, so the stall clock restarts and the turn
        # deadline moves out by the same amount when we hand control back.
        self.last_rx = time.monotonic()
        self.deadline += self.last_rx - started
        return outcome

    def _dispatch(self, message: dict[str, Any]) -> Optional[_Outcome]:
        kind = message.get("type")
        if kind == "event":
            self._on_event(message)
            return None
        if kind == "tool-request":
            return self._on_tool_request(message)
        if kind == "done":
            status = str(message.get("status"))
            # An SDK-reported error arrives as done/status:"error" — a legal message with no
            # detail field, so the host supplies the vocabulary ("sdk-error") itself.
            if status == "error":
                return _Outcome(
                    "error", _FAILURE_TEXT["sdk-error"], usage=message.get("usage")
                )
            return _Outcome(status, usage=message.get("usage"))
        if kind == "failed":
            return _Outcome(
                "error",
                _failure_text(message.get("code"), message.get("detail")),
                resumable=message.get("detail") == _LONG_WAIT_DETAIL,
            )
        return None

    def _on_event(self, message: dict[str, Any]) -> None:
        text = message.get("text")
        if not isinstance(text, str) or not text:
            return
        kind = message.get("kind")
        if kind == "progress":
            self._spinner(f"Cursor: {text}")
        elif kind == "thinking":
            # Actual thinking only; progress never reaches the reasoning pane.
            self.thinking_parts.append(text)
            self.agent._fire_reasoning_delta(text)
        elif kind == "text":
            self._spinner("")
            self.text_parts.append(text)
            self.agent._fire_stream_delta(text)

    def _spinner(self, label: str) -> None:
        """Honest progress on the spinner rail (distinct from the reasoning renderer). Empty clears it."""
        if not label and not self.spinner_on:
            return
        self.spinner_on = bool(label)
        callback = getattr(self.agent, "thinking_callback", None)
        if callback:
            with _suppressed(Exception):
                callback(label)

    def _on_tool_request(self, message: dict[str, Any]) -> Optional[_Outcome]:
        name, args, call_id = (
            message.get("name"),
            message.get("args"),
            message.get("callId"),
        )
        if not isinstance(args, dict):
            return self._reply(call_id, "Tool arguments must be an object.", True)
        if name not in (getattr(self.agent, "valid_tool_names", None) or set()):
            name, args = _resolve_shown_call(self.agent, name, args)
        if name not in (getattr(self.agent, "valid_tool_names", None) or set()):
            return self._reply(call_id, "Tool is not available in this runtime.", True)
        if call_id in self.seen_calls:
            # Call ids are unique per turn; a repeat is a protocol violation and must never run twice.
            return self._reply(call_id, "Duplicate tool call refused.", True)
        self.seen_calls.add(call_id)
        if getattr(self.agent, "_interrupt_requested", False):
            return self._reply(call_id, "Interrupted before the tool ran.", True)
        return self._run_tool(
            f"cursor_{self.turn_id[:8]}_{call_id}", name, args, call_id
        )

    def _run_tool(
        self, hermes_call_id: str, name: str, args: dict[str, Any], call_id: Any
    ) -> Optional[_Outcome]:
        assistant_message = SimpleNamespace(
            content="".join(self.text_parts),
            reasoning="".join(self.thinking_parts) or None,
            tool_calls=[
                SimpleNamespace(
                    id=hermes_call_id,
                    type="function",
                    function=SimpleNamespace(name=name, arguments=json.dumps(args)),
                )
            ],
        )
        self.text_parts, self.thinking_parts = [], []
        assistant_row, duplicate_interim = stage_tool_call_message(
            self.agent,
            assistant_message=assistant_message,
            finish_reason="tool_calls",
            messages=self.messages,
        )
        append_message(self.messages, assistant_row)
        # The tool-call row is durable before any side effect so resume sees what ran.
        if self.agent._flush_messages_to_session_db(self.messages) is False:
            self._cancel()
            return _Outcome("error", "transcript write failed before tool execution")
        # Commentary before a tool reaches non-streaming surfaces (Telegram) only through this hook; it dedups
        # against text already streamed, and only after the row is durable, like the standard loop.
        emit_interim = getattr(self.agent, "_emit_interim_assistant_message", None)
        if emit_interim and not duplicate_interim:
            with _suppressed(Exception):
                emit_interim(assistant_row)
        stream_end = getattr(self.agent, "stream_delta_callback", None)
        if stream_end:
            with _suppressed(Exception):
                stream_end(None)
        self._spinner("")
        self.tool_calls += 1
        self.agent._execute_tool_calls(
            assistant_message, self.messages, self.task_id, self.tool_calls
        )
        if getattr(self.agent, "_incremental_persistence_failed", False):
            self._cancel()
            return _Outcome("error", "transcript write failed after tool execution")
        text, is_error = _tool_result(self.messages, hermes_call_id)
        return self._reply(call_id, text, is_error)

    def _reply(self, call_id: Any, text: str, is_error: bool) -> Optional[_Outcome]:
        sent = self.worker.send(
            {
                "type": "tool-result",
                "turnId": self.turn_id,
                "callId": call_id,
                "text": text,
                "isError": is_error,
            }
        )
        return None if sent else _Outcome("error", self._closed_reason())

    def _closed_reason(self) -> str:
        """Why the pipe is gone. A worker whose SDK run broke writes its own ``failed`` line and exits while
        Hermes is still inside the tool call, so that line is already queued; surface its fixed-vocabulary
        reason instead of only saying the pipe closed. Reads to EOF (bounded), so the line is never missed."""
        deadline = time.monotonic() + _CANCEL_GRACE_SECONDS
        while time.monotonic() < deadline:
            try:
                message = self.worker.inbox.get(timeout=_POLL_SECONDS)
            except queue.Empty:
                continue
            if message is None:
                break
            if message.get("type") == "failed" and message.get("turnId") in (
                self.turn_id,
                None,
            ):
                return _failure_text(message.get("code"))
        return "worker closed before the tool result was delivered"

    def _cancel(self) -> _Outcome:
        """Ask the worker to stop and give it a bounded moment to acknowledge; close() force-kills."""
        self.worker.send({"type": "cancel", "turnId": self.turn_id})
        deadline = time.monotonic() + _CANCEL_GRACE_SECONDS
        while time.monotonic() < deadline:
            try:
                message = self.worker.inbox.get(timeout=_POLL_SECONDS)
            except queue.Empty:
                continue
            if message is None or message.get("type") in ("done", "failed"):
                break
        return _Outcome("cancelled")


# Fixed vocabulary: worker codes map to plain text; unknown codes never echo worker-supplied strings.
_FAILURE_TEXT = {
    "unknown-model": "The selected model is not in your Cursor catalog.",
    "unsupported-effort": "The selected model does not offer that reasoning effort; pick another level or unset it.",
    "catalog-unavailable": "The Cursor model catalog could not be read, so the model was not verified.",
    "auth-rejected": "The Cursor API key was rejected (401/403) — re-enter it: /model, pick Cursor, paste the key.",
    "rate-limit": "Cursor rate-limited the turn (429) — wait a moment and try again.",
    "upstream-error": "Cursor's backend failed to run the turn — retry, or pick another model with /model.",
    "native-tool": "The Cursor model attempted a native tool, which this runtime forbids; the turn was stopped.",
    "sdk-error": "The Cursor SDK failed to run the turn.",
    "bad-environment": "The Cursor worker environment was incomplete.",
    "oversized-message": "The Cursor worker sent an oversized message.",
}


# The worker may add the SDK's own short error code (e.g. "unavailable") to a failed line. It is shown only
# when it is a plain identifier, so SDK free text can never reach the transcript through this field.
_SAFE_DETAIL = re.compile(r"^[A-Za-z0-9_.-]{1,40}$")


def _failure_text(code: Any, detail: Any = None) -> str:
    text = (
        _FAILURE_TEXT.get(code)
        if isinstance(code, str) and code in _FAILURE_TEXT
        else "The Cursor worker failed."
    )
    if isinstance(detail, str) and _SAFE_DETAIL.fullmatch(detail):
        logger.warning("cursor turn failed: code=%s detail=%s", code, detail)
        # For a native-tool stop the worker names the tool the model reached for, not an SDK error code.
        label = "tried" if code == "native-tool" else "SDK code"
        return f"{text} ({label}: {detail})"
    return text


def _tool_result(messages: list[dict[str, Any]], call_id: str) -> tuple[str, bool]:
    row = next(
        (
            m
            for m in reversed(messages)
            if m.get("role") == "tool" and m.get("tool_call_id") == call_id
        ),
        None,
    )
    if row is None:
        return "Tool produced no result.", True
    text = _result_text(row.get("content"))
    return text, _looks_failed(row.get("name"), text)


def _result_text(content: Any) -> str:
    """Model-facing text of a tool result; multimodal envelopes keep their text parts only."""
    if isinstance(content, str):
        return content
    try:
        from agent.tool_executor import (
            _is_multimodal_tool_result,
            _multimodal_text_summary,
        )

        if _is_multimodal_tool_result(content):
            return str(_multimodal_text_summary(content))
    except Exception:
        logger.debug("multimodal tool result summary failed", exc_info=True)
    return json.dumps(content, default=str)


def _looks_failed(name: Any, text: str) -> bool:
    try:
        from agent.tool_executor import _detect_tool_failure

        return bool(_detect_tool_failure(str(name or ""), text)[0])
    except Exception:
        logger.debug("tool failure detection failed; treating result as success", exc_info=True)
        return False


def _turn_timeout() -> float:
    try:
        from hermes_cli.config import load_config

        return float(
            (load_config().get("cursor") or {}).get("turn_timeout")
            or _DEFAULT_TURN_TIMEOUT_SECONDS
        )
    except Exception:
        logger.debug("cursor.turn_timeout config read failed; using default", exc_info=True)
        return _DEFAULT_TURN_TIMEOUT_SECONDS


def _stall_timeout() -> float:
    """Silence window before a wedged run is reaped. The SDK streams status events, so a healthy
    pipe never goes quiet for long; 0 disables. Config: cursor.stall_timeout."""
    try:
        from hermes_cli.config import load_config

        return float(
            (load_config().get("cursor") or {}).get("stall_timeout")
            or _DEFAULT_STALL_TIMEOUT_SECONDS
        )
    except Exception:
        logger.debug("cursor.stall_timeout config read failed; using default", exc_info=True)
        return _DEFAULT_STALL_TIMEOUT_SECONDS


def _failed_result(agent, messages: list[dict[str, Any]], error: str) -> dict[str, Any]:
    return _turn_result(
        _consume_user_interrupt(agent),
        messages,
        api_calls=0,
        completed=False,
        error=error,
        final_response=f"Cursor runtime failed: {error}",
        agent_persisted=True,
    )


def _finish(
    agent,
    turn: _Turn,
    outcome: _Outcome,
    messages: list[dict[str, Any]],
    original_user_message: Any,
    should_review_memory: bool,
) -> dict[str, Any]:
    turn._spinner("")
    interrupt = _consume_user_interrupt(agent, outcome.status == "cancelled")
    completed = outcome.status == "finished"
    final_text = "".join(turn.text_parts) if completed else ""
    if final_text:
        row = agent._build_assistant_message(
            SimpleNamespace(
                content=final_text,
                tool_calls=None,
                reasoning="".join(turn.thinking_parts) or None,
            ),
            "stop",
        )
        append_message(messages, row)
    usage_result = record_usage(agent, outcome.usage, single_step=turn.tool_calls == 0)
    flushed = agent._flush_messages_to_session_db(messages) is not False
    agent._iters_since_skill = getattr(agent, "_iters_since_skill", 0) + turn.tool_calls
    if completed:
        _call_guarded(
            getattr(agent, "_sync_external_memory_for_turn", None),
            "external memory sync raised",
            kwargs=dict(
                original_user_message=original_user_message,
                final_response=final_text,
                interrupted=False,
                messages=messages,
            ),
        )
    if completed and not flushed:
        # Output was already streamed; never report it as saved. agent_persisted stays True so the
        # gateway does not re-insert rows the agent already owns (same stance as the codex path).
        logger.warning(
            "cursor_sdk turn was delivered but NOT persisted (session=%s)",
            getattr(agent, "session_id", None),
        )
        completed, outcome = (
            False,
            _Outcome("error", "transcript write failed after the turn"),
        )
    error = (
        None
        if completed or interrupt[0]
        else (outcome.error or f"turn ended with status {outcome.status}")
    )
    return _turn_result(
        interrupt,
        messages,
        api_calls=1,
        completed=completed,
        error=error,
        final_response=final_text
        or (f"Cursor runtime failed: {error}" if error else ""),
        agent_persisted=True,
        **usage_result,
    )
