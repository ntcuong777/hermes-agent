/** fork: the `markdown.fences` contribution area (C243). A plugin claims a fence language and draws the fenced block
 *  itself (crow's `crow-widget` fence is the first user); core only offers the call.
 *
 *  Contract, kept small on purpose:
 *  - a contribution is `{ area: MARKDOWN_FENCE_AREA, data: { lang, render } }`; `lang` is one language or a list
 *    (compared case-insensitively), `render(ctx)` answers a node, or null to decline;
 *  - the first contribution that answers a node wins; a null, an empty answer (undefined, a boolean) or a throw
 *    counts as "declined" and the next claimant is asked, then the stock code block;
 *  - a node that throws while React renders it is caught by a boundary around it and the stock code block is drawn
 *    in its place (one bad widget never blanks the message);
 *  - with no contribution for the language nothing here runs and the output is byte-identical to upstream.
 *
 *  `open` is true while the stream is inside this fence and has not closed it yet: the plugin should answer a
 *  placeholder then, never half a body. `streaming` is true while the message streams (the fence may be closed).
 *  A fence that never closes ends as a normal code block: once the stream ends `open` is false and a plugin that
 *  cannot parse the body declines. Pure logic only: the components are in `markdown-fence-slot.tsx`. */
import type { ReactNode } from 'react'

import type { Contribution } from '@/contrib/types'

export const MARKDOWN_FENCE_AREA = 'markdown.fences'

/** What `render` is called with. */
export interface MarkdownFenceContext {
  /** The fence's language, as written (the match against `lang` is case-insensitive). */
  lang: string
  /** The fenced text (no fence lines). */
  body: string
  /** True while the stream is inside this very fence and it has not closed yet. */
  open: boolean
  /** True while the surrounding message is still streaming. */
  streaming: boolean
  /** The chat whose transcript draws the fence (stored id, else runtime id), or null before it has a session. Pass it
   *  to `host.composer.*` so an action lands in THIS chat's composer. */
  sessionId: null | string
}

/** `data` of a `markdown.fences` contribution. */
export interface MarkdownFenceContribution {
  lang: readonly string[] | string
  render: (ctx: MarkdownFenceContext) => ReactNode
}

const warned = new Set<string>()

const data = (c: Pick<Contribution, 'data'>) => c.data as Partial<MarkdownFenceContribution> | undefined

/** True when `c` claims `lang` and can render it. */
export function claimsFence(c: Pick<Contribution, 'data'>, lang: string): boolean {
  const d = data(c)

  if (!d || typeof d.render !== 'function') {
    return false
  }

  const wanted = lang.toLowerCase()
  const langs = Array.isArray(d.lang) ? d.lang : [d.lang]

  return langs.some(l => typeof l === 'string' && l.toLowerCase() === wanted)
}

const isNode = (v: unknown) => v !== null && v !== undefined && typeof v !== 'boolean'

/** First node a claimant answers, or null (nobody claims it, all decline or throw). A throw is logged once per
 *  contribution and message and counts as a decline. */
export function resolveFence(contributions: readonly Contribution[], ctx: MarkdownFenceContext): ReactNode {
  for (const c of contributions) {
    if (!claimsFence(c, ctx.lang)) {
      continue
    }

    try {
      const node = data(c)!.render!(ctx)

      if (isNode(node)) {
        return node
      }
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error)
      const key = `${c.id}\u0000${message}`

      if (!warned.has(key)) {
        warned.add(key)
        console.warn(`[${c.source ?? 'core'}] markdown fence renderer "${c.id}" threw; drawing the code block:`, error)
      }
    }
  }

  return null
}

// Linear on any line: the lookahead replaces a trailing `[^`]*$`, which overlapped the language group and made a
// long line with a late backtick quadratic. The info string may hold no backtick anywhere (CommonMark).
const OPENER = /^[ \t>]*(`{3,}|~{3,})(?![^`]*`)[ \t]*([^\s`]*)/
const CLOSER = /^[ \t>]*(`{3,}|~{3,})[ \t]*$/

/** The fence the text ends inside (opened, not closed), or null. Liberal about indentation and `>` prefixes: a
 *  false positive only shows a placeholder while streaming, a false negative only draws the code block until the
 *  fence closes. */
export function openFenceOf(text: string): { body: string; lang: string } | null {
  let fence: { char: string; lang: string; len: number; start: number } | null = null
  let from = 0
  const lines: string[] = []

  while (from <= text.length) {
    const nl = text.indexOf('\n', from)
    const end = nl === -1 ? text.length : nl
    const line = text.slice(from, end).replace(/\r$/, '')
    lines.push(line)

    if (fence) {
      const m = CLOSER.exec(line)

      if (m && m[1][0] === fence.char && m[1].length >= fence.len) {
        fence = null
      }
    } else {
      const m = OPENER.exec(line)

      if (m) {
        fence = { char: m[1][0], len: m[1].length, lang: m[2].toLowerCase(), start: lines.length - 1 }
      }
    }

    if (nl === -1) {
      break
    }

    from = nl + 1
  }

  return fence ? { body: lines.slice(fence.start + 1).join('\n'), lang: fence.lang } : null
}

const norm = (s: string) =>
  s
    .split('\n')
    .map(l => l.trimStart())
    .join('\n')
    .trimEnd()

/** True when the block drawn as `language`/`code` is the fence `text` is still inside. A closed earlier fence with
 *  the same language and body would match too; it is then a placeholder for as long as the stream goes on. */
export function isOpenFence(text: string, language: string, code: string): boolean {
  const open = openFenceOf(text)

  return open !== null && open.lang === language.toLowerCase() && norm(open.body) === norm(code)
}
