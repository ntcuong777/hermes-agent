// @vitest-environment jsdom
// The markdownFence seam (C244): neutral without a renderer, a node replaces the block, null or a throw keeps
// the stock code block, a render-time throw is caught per fence, and an open fence is only offered while streaming.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { renderToStaticMarkup } from "react-dom/server";

import { Markdown } from "@/components/Markdown";
import { selectPluginProfile } from "@/plugins/registry";
import {
  clearMarkdownFences,
  registerMarkdownFence,
  type MarkdownFenceContext,
} from "./markdown-fence";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT =
  true;

const STOCK_CLASS =
  "bg-secondary/60 border border-border px-3 py-2.5 text-xs font-mono leading-relaxed overflow-x-auto";
const DOC = 'before\n\n```crow-widget\n{"v":1}\n```\n\nafter';

let container: HTMLDivElement;
let root: Root;

const show = (md: string, streaming = false): string => {
  act(() => {
    root.render(<Markdown content={md} streaming={streaming} />);
  });
  return container.innerHTML;
};

beforeEach(() => {
  clearMarkdownFences();
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
  vi.spyOn(console, "warn").mockImplementation(() => {});
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
  clearMarkdownFences();
  vi.restoreAllMocks();
});

describe("markdownFence seam", () => {
  it("with no renderer the code block is exactly the stock one (also for an unregistered language)", () => {
    const html = show(DOC);
    expect(html).toBe(
      `<div class="text-sm text-foreground leading-relaxed space-y-2"><p>before</p><pre class="${STOCK_CLASS}"><code>{"v":1}</code></pre><p>after</p></div>`,
    );
    // The server renderer (no effects, no subscriptions) draws the same markup as well.
    expect(renderToStaticMarkup(<Markdown content={DOC} />)).toContain(
      `<pre class="${STOCK_CLASS}"><code>{&quot;v&quot;:1}</code></pre>`,
    );
    registerMarkdownFence("p", ["other"], () => <b>x</b>);
    expect(show(DOC)).toBe(html);
  });

  it("a registered node replaces the block, the rest of the message is untouched", () => {
    registerMarkdownFence("p", ["crow-widget"], (c) => <i data-body={c.body}>w</i>);
    const html = show(DOC);
    expect(html).toContain('<i data-body="{&quot;v&quot;:1}">w</i>');
    expect(html).not.toContain("<pre");
    expect(html).toContain("<p>before</p>");
    expect(html).toContain("<p>after</p>");
  });

  it("matches the language case-insensitively and takes a dashed word whole", () => {
    registerMarkdownFence("p", "Crow-Widget", () => <i>hit</i>);
    expect(show("```crow-widget\nx\n```")).toContain("<i>hit</i>");
    expect(show("```crow\nx\n```")).toContain("<pre");
    expect(show("```crow-widget-js\nx\n```")).toContain("<pre");
  });

  it("null (and a throw) keeps the stock block; the first non-null answer wins", () => {
    const stock = show(DOC);
    registerMarkdownFence("a", ["crow-widget"], () => null);
    expect(show(DOC)).toBe(stock);
    registerMarkdownFence("b", ["crow-widget"], () => {
      throw new Error("boom");
    });
    expect(show(DOC)).toBe(stock);
    registerMarkdownFence("c", ["crow-widget"], () => <i>c</i>);
    registerMarkdownFence("d", ["crow-widget"], () => <i>d</i>);
    expect(show(DOC)).toContain("<i>c</i>");
    expect(show(DOC)).not.toContain("<i>d</i>");
  });

  it("a node that throws while rendering falls back to the stock block for that fence only", () => {
    function Bad(): never {
      throw new Error("render boom");
    }
    registerMarkdownFence("p", ["bad"], () => <Bad />);
    registerMarkdownFence("p2", ["good"], () => <i>ok</i>);
    const html = show("```bad\nx\n```\n\n```good\ny\n```\n\ntail");
    expect(html).toContain(`<pre class="${STOCK_CLASS}"><code>x</code></pre>`);
    expect(html).toContain("<i>ok</i>");
    expect(html).toContain("<p>tail</p>");
  });

  it("an open fence is offered with open and streaming only while streaming", () => {
    const seen: MarkdownFenceContext[] = [];
    registerMarkdownFence("p", ["crow-widget"], (c) => {
      seen.push(c);
      return c.open ? <i>loading</i> : <i>done</i>;
    });
    const partial = 'text\n\n```crow-widget\n{"v":1,"tit';
    expect(show(partial, true)).toContain("<i>loading</i>");
    expect(seen.at(-1)).toEqual({
      lang: "crow-widget",
      body: '{"v":1,"tit',
      open: true,
      streaming: true,
    });
    seen.length = 0;
    // The stream ended and the fence never closed: a normal code block, the renderer is not asked.
    const html = show(partial, false);
    expect(html).toContain(`<pre class="${STOCK_CLASS}">`);
    expect(html).not.toContain("<i>");
    expect(seen).toEqual([]);
    // A closed fence while streaming is offered as finished.
    seen.length = 0;
    expect(show("```crow-widget\n{}\n```", true)).toContain("<i>done</i>");
    expect(seen[0]).toMatchObject({ open: false, streaming: true });
  });

  it("a renderer registered after the message was drawn takes effect (bundles load late)", () => {
    expect(show(DOC)).toContain("<pre");
    act(() => registerMarkdownFence("late", ["crow-widget"], () => <i>late</i>));
    expect(container.innerHTML).toContain("<i>late</i>");
  });

  it("the stock block still carries the streaming caret", () => {
    expect(show("```js\nx", true)).toContain("animate-pulse");
  });

  it("selecting another plugin profile forgets the renderers", async () => {
    registerMarkdownFence("p", ["crow-widget"], () => <i>w</i>);
    expect(show(DOC)).toContain("<i>w</i>");
    selectPluginProfile(`other-${Math.random()}`);
    await act(async () => {
      await Promise.resolve();
    });
    expect(container.innerHTML).toContain("<pre");
    selectPluginProfile("");
  });
});
