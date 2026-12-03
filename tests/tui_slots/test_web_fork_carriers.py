"""The fork's carriers in upstream-owned dashboard files (C244): each file is upstream's blob plus listed fork lines.

The web twin of `test_desktop_fork_carriers.py`. A carrier is a line the fork adds to an upstream file of `web/src` so a
fork-owned module under `web/src/fork/` is reached: the `markdownFence` seam (`Markdown.tsx` draws every fenced block
through `ForkFence`; `registry.ts` exposes `registerMarkdownFence` to plugin bundles) and the chat prefill
(`ChatPage.tsx` listens for `hermes:chat-prefill`). A merge that drops a carrier leaves the plugin
`crow-widgets-web` drawing nothing, silently, so two guards: an import from a fork module that nothing uses in its file
is a dead carrier, and each file pinned here is its upstream blob once its fork lines are put back.
"""
import hashlib
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "web" / "src"
FORK = WEB / "fork"
FORK_MODULE = re.compile(r"""import\s*\{([^}]+)\}\s*from\s*['"]@/fork/([^'"]+)['"]""")

# (file under web/src, the upstream git blob it is built on, [(upstream text, fork text), ...]).
# To re-pin after an upstream change: read the merge diff of the file, then take the blob from
# `git rev-parse <upstream ref>:web/src/<file>` once the fork lines are exactly these.
CARRIERS = (
    ("components/Markdown.tsx", "a78c4430c343a914ac9c6945084290ba62bb53fd", (
        ('import { useMemo, type ReactNode } from "react";\n',
         'import { useMemo, type ReactNode } from "react";\n'
         'import { ForkFence } from "@/fork/ForkFence"; // fork: markdownFence seam (C244)\n'),
        ("          caret={caret && i === blocks.length - 1 ? caret : null}\n",
         "          caret={caret && i === blocks.length - 1 ? caret : null}\n"
         "          streaming={!!streaming && i === blocks.length - 1} // fork: markdownFence seam\n"),
        ('  | { type: "code"; lang: string; content: string }',
         '  | { type: "code"; lang: string; content: string; open: boolean }'),
        ("line.match(/^```(\\w*)/);", "line.match(/^```([\\w-]*)/); // fork: `-` so `crow-widget` is one word"),
        ('      i++; // skip closing ```\n      blocks.push({ type: "code", lang, content: codeLines.join("\\n") });',
         '      const open = i >= lines.length; // fork: no closing fence yet (markdownFence seam)\n'
         '      i++; // skip closing ```\n'
         '      blocks.push({ type: "code", lang, content: codeLines.join("\\n"), open });'),
        ("  caret,\n}: {\n  block: BlockNode;\n  highlightTerms?: string[];\n  caret?: ReactNode;\n}) {",
         "  caret,\n  streaming,\n}: {\n  block: BlockNode;\n  highlightTerms?: string[];\n  caret?: ReactNode;\n"
         "  streaming?: boolean;\n}) {"),
        ('''    case "code":
      return (
        <pre className="bg-secondary/60 border border-border px-3 py-2.5 text-xs font-mono leading-relaxed overflow-x-auto">
          <code>
            {block.content}
            {caret}
          </code>
        </pre>
      );
''', '''    case "code":
      return (
        <ForkFence
          lang={block.lang}
          body={block.content}
          open={block.open}
          streaming={!!streaming}
          stock={
            <pre className="bg-secondary/60 border border-border px-3 py-2.5 text-xs font-mono leading-relaxed overflow-x-auto">
              <code>
                {block.content}
                {caret}
              </code>
            </pre>
          }
        />
      );
'''),
    )),
    ("plugins/registry.ts", "e1e0be20b91a0b9bcbc8936733a2850835fd93ca", (
        ('import { clearPluginSlots, registerSlot, PluginSlot } from "./slots";\n',
         'import { clearPluginSlots, registerSlot, PluginSlot } from "./slots";\n'
         'import { clearMarkdownFences, registerMarkdownFence } from "@/fork/markdown-fence"; '
         '// fork: markdownFence seam (C244)\n'),
        ("  clearPluginSlots();\n  queueMicrotask(_notify);", "  clearPluginSlots();\n  clearMarkdownFences();\n  queueMicrotask(_notify);"),
        ('SDK_CONTRACT_VERSION = "1.1.0"', 'SDK_CONTRACT_VERSION = "1.2.0"'),
        ("      if (!_fromOtherProfile()) registerSlot(plugin, slot, component);\n    },\n",
         "      if (!_fromOtherProfile()) registerSlot(plugin, slot, component);\n    },\n"
         "    // fork (C244): draw a fenced markdown block of the given languages; see fork/markdown-fence.ts\n"
         "    registerMarkdownFence: (plugin, langs, render) => {\n"
         "      if (!_fromOtherProfile()) registerMarkdownFence(plugin, langs, render);\n    },\n"),
    )),
    ("pages/ChatPage.tsx", "6ecee8c55927d4520387d411f0cf5cb674a2f243", (
        ('import { useNavigate, useSearchParams } from "react-router";\n',
         'import { useNavigate, useSearchParams } from "react-router";\n'
         'import { attachChatPrefill } from "@/fork/chat-prefill"; // fork: chat prefill carrier (C244)\n'),
        ("  useEffect(() => {\n    // Don't spawn the chat PTY (and the TUI/agent bootstrap it triggers)",
         '''  // fork: a plugin asks to fill the composer (never sends); see fork/chat-prefill.ts (C244)
  useEffect(
    () =>
      attachChatPrefill({
        live: () => {
          const ws = wsRef.current;
          const term = termRef.current;
          const ready =
            ws?.readyState === WebSocket.OPEN &&
            !shouldBlockPtyInput(ptyStateRef.current);
          return term && ready ? term : null;
        },
        show: () => {
          if (!isActiveRef.current) navigate("/chat");
        },
      }),
    [navigate],
  );

  useEffect(() => {
    // Don't spawn the chat PTY (and the TUI/agent bootstrap it triggers)'''),
    )),
)


def _blob(text: str) -> str:
    data = text.encode("utf-8")
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def _upstream_sources():
    return sorted(p for p in WEB.rglob("*") if p.suffix in (".ts", ".tsx")
                  and ".test." not in p.name and FORK not in p.parents)


def test_every_fork_module_import_is_used_in_its_file():
    dead = []
    for source in _upstream_sources():
        text = source.read_text(encoding="utf-8")
        for match in FORK_MODULE.finditer(text):
            elsewhere = text[:match.start()] + text[match.end():]
            for name in match.group(1).split(","):
                name = name.strip().removeprefix("type ").split(" as ")[-1].strip()
                if name and not re.search(rf"\b{re.escape(name)}\b", elsewhere):
                    dead.append(f"{source.relative_to(WEB).as_posix()}: {name} from '@/fork/{match.group(2)}'")
    assert not dead, ("a carrier that nothing calls any more (upstream moved the code that used it): "
                      f"{dead}; re-apply the carrier where the code went, or drop the import")


def test_the_fork_modules_are_imported_by_the_carrier_files():
    imported = {m.group(2) for p in _upstream_sources() for m in FORK_MODULE.finditer(p.read_text(encoding="utf-8"))}
    assert {"ForkFence", "markdown-fence", "chat-prefill"} <= imported


@pytest.mark.parametrize("path, blob, edits", CARRIERS, ids=[c[0] for c in CARRIERS])
def test_the_file_is_upstream_plus_its_fork_lines(path, blob, edits):
    text = (WEB / path).read_text(encoding="utf-8")
    for upstream, fork in edits:
        assert text.count(fork) == 1, f"{path}: the fork line is not there exactly once: {fork!r}"
        text = text.replace(fork, upstream, 1)
    assert _blob(text) == blob, (f"{path}: not upstream {blob[:12]} plus its fork lines; upstream changed the "
                                 "file (read the merge diff, re-pin the blob) or a fork line moved")


def test_the_sdk_contract_declares_the_seam():
    text = (WEB / "plugins" / "sdk.d.ts").read_text(encoding="utf-8")
    assert "registerMarkdownFence(" in text
