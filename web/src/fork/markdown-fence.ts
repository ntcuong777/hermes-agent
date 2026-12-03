/**
 * Fork seam: `markdownFence` on the dashboard plugin API (C244).
 *
 * A dashboard plugin bundle calls
 * `window.__HERMES_PLUGINS__.registerMarkdownFence(plugin, langs, render)` to draw a fenced block of one of
 * `langs` itself. `components/Markdown.tsx` offers every fenced block to `ForkFence`, which asks the
 * renderers in registration order: the first answer that is not null wins, and a renderer that throws counts
 * as null. With no renderer registered, `ForkFence` returns the stock code block it was given, so the output
 * is byte-identical to a build without this file.
 *
 * Contract of `render(ctx)`:
 *   lang       the fence info word as written (matched case-insensitively against `langs`)
 *   body       the text between the fences (so far, while the fence is open)
 *   open       true while the closing fence has not arrived yet (only offered while the reply streams)
 *   streaming  true while the message this block belongs to is still streaming
 * A block whose fence never closes is NOT offered once streaming is over: it ends as a normal code block.
 * The returned node is drawn inside an error boundary: if it throws while rendering, the stock code block is
 * drawn for that fence only, never a blank message. Registrations are per profile (`selectPluginProfile`
 * clears them) and `ForkFence` re-renders when one is added or cleared, because bundles load after messages.
 */
import type { ReactNode } from "react";

export interface MarkdownFenceContext {
  lang: string;
  body: string;
  open: boolean;
  streaming: boolean;
}

export type MarkdownFenceRenderer = (
  ctx: MarkdownFenceContext,
) => ReactNode | null;

interface Entry {
  plugin: string;
  langs: ReadonlySet<string>;
  render: MarkdownFenceRenderer;
}

let entries: readonly Entry[] = [];
let epoch = 0;
const listeners = new Set<() => void>();

function changed(): void {
  epoch += 1;
  for (const fn of listeners) {
    try {
      fn();
    } catch {
      /* a broken subscriber must not stop the others */
    }
  }
}

/** Register (or replace, per plugin) a renderer for the fence languages `langs`. */
export function registerMarkdownFence(
  plugin: string,
  langs: readonly string[] | string,
  render: MarkdownFenceRenderer,
): void {
  if (typeof render !== "function") return;
  const list = typeof langs === "string" ? [langs] : [...langs];
  const set = new Set(
    list.filter((l) => typeof l === "string").map((l) => l.toLowerCase()),
  );
  entries = [
    ...entries.filter((e) => e.plugin !== plugin),
    { plugin, langs: set, render },
  ];
  changed();
}

/** Forget every renderer (the selected profile changed). */
export function clearMarkdownFences(): void {
  if (entries.length === 0) return;
  entries = [];
  queueMicrotask(changed);
}

export function onMarkdownFencesChanged(fn: () => void): () => void {
  listeners.add(fn);
  return () => {
    listeners.delete(fn);
  };
}

export function markdownFenceEpoch(): number {
  return epoch;
}

const declined = (v: unknown): boolean =>
  v === null || v === undefined || v === false;

/** First non-null answer of the renderers for `ctx.lang`; null when none answers or a renderer throws. */
export function renderMarkdownFence(ctx: MarkdownFenceContext): ReactNode {
  const lang = ctx.lang.toLowerCase();
  for (const entry of entries) {
    if (!entry.langs.has(lang)) continue;
    try {
      const node = entry.render(ctx);
      if (!declined(node)) return node;
    } catch (err) {
      console.warn(`[markdownFence] ${entry.plugin} threw:`, err);
    }
  }
  return null;
}
