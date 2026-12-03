# web/src/fork/ (C244)

Fork-owned modules the dashboard reaches through one carrier line each in an upstream file (the web twin of
`apps/desktop/src/fork/`). Behaviour lives in nix-darwin plugins (`hermes/plugins/crow-widgets-web`); this directory
only offers the attachment points and must stay neutral when no plugin uses them.

- `markdown-fence.ts`: the registry behind `registerMarkdownFence` on the dashboard plugin API. `ForkFence.tsx`: the call
  site of `components/Markdown.tsx` (the stock code block is passed in and returned when no renderer answers).
  Carrier: the `case "code"` branch of `Block` and the `open` flag of `parseBlocks`. Tests: `markdown-fence.test.tsx`.
- `chat-prefill.ts`: `hermes:chat-prefill` window event, handled by `ChatPage` (carrier: one `useEffect`), pastes a
  sanitized one-line text into the embedded TUI composer and never sends. The text is kept out of the composer's own
  grammar: a leading `/`, `!` or digit gets a `Widget: ` prefix (slash command, shell.exec, an answer to an open
  approval prompt) and `{!` becomes `{ !` (shell interpolation). The page cannot see the TUI overlay state (a PTY behind
  xterm.js), so `ChatPage` does not refuse a prefill while an approval is up; these guards are the mitigation. The
  event has no origin check: a same-origin plugin already holds the session token. Tests: `chat-prefill.test.ts`.

Guard: `tests/tui_slots/test_web_fork_carriers.py` (each carrier file is upstream's blob plus the fork lines, and a
fork import nothing uses is a dead carrier). It is in the upstream gate's footprint group.
