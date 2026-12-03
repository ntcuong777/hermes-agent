// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";

import {
  attachChatPrefill,
  CHAT_PREFILL_EVENT,
  CHAT_PREFILL_MAX,
  sanitizePrefill,
} from "./chat-prefill";

const ask = (text: unknown): boolean =>
  window.dispatchEvent(
    new CustomEvent(CHAT_PREFILL_EVENT, { detail: { text }, cancelable: true }),
  );

let off: (() => void) | null = null;
afterEach(() => {
  off?.();
  off = null;
});

describe("sanitizePrefill", () => {
  it("flattens to one line, drops control and bidi characters", () => {
    expect(sanitizePrefill("a\r\nb\u0007\tc‮ d")).toBe("a b c d");
    expect(sanitizePrefill("x\u001b[2Jy")).toBe("x [2Jy");
  });
  it("marks a leading slash so it is never a command", () => {
    expect(sanitizePrefill("/exit")).toBe("Widget: /exit");
    expect(sanitizePrefill("  /new")).toBe("Widget: /new");
  });
  it("marks a leading shell bang or digit so it is never a shell command or an approval answer", () => {
    expect(sanitizePrefill("!rm -rf ~")).toBe("Widget: !rm -rf ~");
    expect(sanitizePrefill("1")).toBe("Widget: 1");
    expect(sanitizePrefill("2 and more")).toBe("Widget: 2 and more");
    expect(sanitizePrefill("why 1?")).toBe("why 1?");
  });
  it("neutralizes shell interpolation anywhere in the line", () => {
    expect(sanitizePrefill("run {!ls} now")).toBe("run { !ls} now");
    expect(sanitizePrefill("x {!a} {!b}")).not.toMatch(/\{!/);
    expect(sanitizePrefill("{!ls}")).not.toMatch(/\{!/);
  });
  it("caps the length and rejects non-strings", () => {
    expect(sanitizePrefill("a".repeat(CHAT_PREFILL_MAX + 50))).toHaveLength(CHAT_PREFILL_MAX);
    expect(sanitizePrefill(42)).toBe("");
    expect(sanitizePrefill("\n\n")).toBe("");
  });
});

describe("attachChatPrefill", () => {
  it("pastes into a live terminal, focuses it, cancels the event, and never sends a Return", () => {
    const term = { paste: vi.fn(), focus: vi.fn() };
    const show = vi.fn();
    off = attachChatPrefill({ live: () => term, show });
    expect(ask("why?\nplease")).toBe(false);
    expect(term.paste).toHaveBeenCalledExactlyOnceWith("why? please");
    expect(term.paste.mock.calls[0][0]).not.toMatch(/[\r\n]/);
    expect(term.focus).toHaveBeenCalled();
    expect(show).toHaveBeenCalledTimes(1);
  });
  it("leaves the event uncanceled when no chat is connected, still showing the tab", () => {
    const show = vi.fn();
    off = attachChatPrefill({ live: () => null, show });
    expect(ask("hi")).toBe(true);
    expect(show).toHaveBeenCalledTimes(1);
  });
  it("ignores an empty request and stops after unsubscribe", () => {
    const term = { paste: vi.fn(), focus: vi.fn() };
    off = attachChatPrefill({ live: () => term, show: () => {} });
    expect(ask("")).toBe(true);
    off();
    off = null;
    expect(ask("x")).toBe(true);
    expect(term.paste).not.toHaveBeenCalled();
  });
});
