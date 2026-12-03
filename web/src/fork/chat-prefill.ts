/**
 * Fork seam: put text into the dashboard chat input without sending it (C244).
 *
 * The dashboard's chat is the embedded `hermes --tui` behind an xterm.js terminal, so "the chat input" is
 * the TUI composer reached through the PTY socket. A plugin asks for a prefill by dispatching a cancelable
 * window event `hermes:chat-prefill` with `detail: { text }`; `ChatPage` handles it through
 * `attachChatPrefill` and calls `preventDefault()` when the text went to a live terminal. `dispatchEvent`
 * returning true therefore means "nobody took it" (no chat connected yet): the plugin says so.
 *
 * The text goes in as a paste (`term.paste`, bracketed when the TUI asked for it) after being flattened to
 * one line with control characters removed, so it can never contain the Return that would send it. The TUI
 * composer has more grammar than plain text, so the text is also kept out of it: a leading `/` (slash command),
 * `!` (shell.exec) or digit (answers an open approval prompt) is prefixed with `Widget: `, and `{!` (shell
 * interpolation anywhere in the line) becomes `{ !`. It never sends. The page cannot see the TUI's overlay state
 * (it is a PTY behind xterm.js), so these guards, not a "no overlay" check, are what keep a widget's text inert.
 */
export const CHAT_PREFILL_EVENT = "hermes:chat-prefill";
export const CHAT_PREFILL_MAX = 4000;

// C0, DEL, C1, line and paragraph separators, bidi marks and isolates.
const UNSAFE = new RegExp(
  // eslint-disable-next-line no-control-regex
  "[\\u0000-\\u001f\\u007f-\\u009f\\u2028\\u2029\\u200e\\u200f\\u202a-\\u202e\\u2066-\\u2069]+",
  "g",
);

/** One line, no control or bidi characters, no leading TUI grammar (`/`, `!`, digit) and no `{!` interpolation.
 *  Empty string when nothing is left. */
export function sanitizePrefill(raw: unknown): string {
  if (typeof raw !== "string") return "";
  const flat = raw
    .replace(UNSAFE, " ")
    .replace(/ {2,}/g, " ")
    .replace(/\{\s*!/g, "{ !")
    .trim()
    .slice(0, CHAT_PREFILL_MAX);
  return /^[/!\d]/.test(flat) ? `Widget: ${flat}` : flat;
}

export interface ChatPrefillTarget {
  /** The terminal and an open, accepting socket, or null when the chat is not connected. */
  live: () => { paste: (text: string) => void; focus: () => void } | null;
  /** Show the chat tab (the terminal is hidden on other routes). */
  show: () => void;
}

/** Listen for prefill requests; returns the unsubscribe. */
export function attachChatPrefill(target: ChatPrefillTarget): () => void {
  const onRequest = (ev: Event): void => {
    const text = sanitizePrefill((ev as CustomEvent<{ text?: unknown }>).detail?.text);
    if (!text) return;
    const term = target.live();
    target.show();
    if (!term) return; // not connected: leave the event uncanceled so the sender can tell
    term.paste(text);
    term.focus();
    // The tab may still be display:none: focus again once it is shown.
    if (typeof requestAnimationFrame === "function") requestAnimationFrame(() => term.focus());
    ev.preventDefault();
  };
  window.addEventListener(CHAT_PREFILL_EVENT, onRequest);
  return () => window.removeEventListener(CHAT_PREFILL_EVENT, onRequest);
}
