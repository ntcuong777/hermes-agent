"""Hook names the fork adds to upstream ``VALID_HOOKS``.

``hermes_cli.plugins`` unions this set in. The names are the registry: plugins
attach by them, and the call sites stay one line in the upstream files.
"""

FORK_HOOKS = {
    "observe_steer_injection",  # Optional, per-submission observer after the user row is appended.
    # transform_request_messages: per provider request, where select_context lands.
    # Return a replacement message list or None. First valid list wins.
    "transform_request_messages",
    # transform_status_bar_fields: session.usage bar rows. Must not block.
    "transform_status_bar_fields",
    # Session-lane seam (gateway/session_lane_seam.py).
    "observe_session_check",
    "wrap_session_call",
    "route_lane_operation",
    # Spec 04 seams.
    "resolve_write_policy",
    "resolve_tool_result_limits",
    "resolve_reply_max_tokens",
    # footer / usage_extra: text a plugin adds under the runtime footer / to /usage (gateway/footer_hooks.py).
    "footer",
    "usage_extra",
    # transform_terminal_command: after the approval guards, before the command runs. Kwargs: command,
    # env_type. Return a replacement command string or None; guards and approvals see the original.
    "transform_terminal_command",
    # resolve_credential_pin: per credential-pool selection. Kwargs: provider, entry_ids (the entries available now).
    # Return the id of the ONE entry the running session is pinned to, or None. A pinned session is served by that
    # entry or by nothing (never another account). First string wins; a hook error leaves the pool unpinned.
    "resolve_credential_pin",
    # list_provider_accounts: per model list and per account pick (acp_adapter/account_choices.py). Kwargs: provider,
    # session_ids (the ids a turn pins under), model (the session's current model). Return the USABLE accounts as
    # [{"key", "label", "current", "pinned", "signed_out", "pin", "restore"}]: "pin" and "restore" are the plugin's
    # own slash commands that pin the session to this account and put the pin back as it is now. Must be fast: no
    # network. First list wins; no answer or an error leaves the model list without accounts.
    "list_provider_accounts",
    # transform_request_tools: per provider request, on the tool list every transport builds from. Kwargs: tools
    # (the schemas), provider, model. Return a replacement list or None; the agent's own list is never touched.
    # First valid list wins; a hook error leaves the tools as they were.
    "transform_request_tools",
    # resolve_tool_call: for a runtime that bridges tools itself (Cursor's worker), a call whose name is not a tool this
    # agent has. Kwargs: name, arguments (JSON string), valid_names. Return {"name": ..., "arguments": ...} naming the real
    # tool (arguments optional), or None. First dict naming a valid tool wins; a hook error leaves the call as it was.
    # The standard loop reaches the same plugin through a core patch (turn_tool_validation is kept byte-identical).
    "resolve_tool_call",
}
