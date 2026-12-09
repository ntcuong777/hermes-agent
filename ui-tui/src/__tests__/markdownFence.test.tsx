// The `markdown.fence` slot (core seam for extensions that draw a fenced block): with no extension the output is the
// code block it always was; a node from the extension replaces it; a throw falls back; an unfinished fence is offered
// only while streaming.
import { PassThrough } from 'stream'

import { Box, renderSync, Text } from '@hermes/ink'
import { stripAnsi } from '@hermes/shared/ansi'
import React from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { Md } from '../components/markdown.js'
import { StreamingMd } from '../components/streamingMarkdown.js'
import type { SlotDef } from '../sdk/ext/contract.js'
import { extensionHost } from '../sdk/ext/host.js'
import { createFakeHost } from '../sdk/ext/testing.js'
import { DEFAULT_THEME } from '../theme.js'

const ESC = String.fromCharCode(27)
const CSI_RE = new RegExp(`${ESC}\\[[0-?]*[ -/]*[@-~]`, 'g')

const renderPlain = (node: React.ReactNode) => {
  const stdout = new PassThrough()
  const stdin = new PassThrough()
  const stderr = new PassThrough()
  let output = ''

  Object.assign(stdout, { columns: 80, isTTY: false, rows: 24 })
  Object.assign(stdin, { isTTY: false })
  Object.assign(stderr, { isTTY: false })
  stdout.on('data', chunk => {
    output += chunk.toString()
  })

  const instance = renderSync(node, {
    patchConsole: false,
    stderr: stderr as unknown as NodeJS.WriteStream,
    stdin: stdin as unknown as NodeJS.ReadStream,
    stdout: stdout as unknown as NodeJS.WriteStream
  })

  instance.unmount()
  instance.cleanup()

  return output
    .split('\n')
    .map(line => stripAnsi(line).replace(CSI_RE, '').trimEnd())
    .join('\n')
}

const md = (text: string, props: { streaming?: boolean } = {}) =>
  React.createElement(Box, { width: 60 }, React.createElement(Md, { t: DEFAULT_THEME, text, ...props }))

// Md keeps a render cache keyed by its text, so every case gets text of its own.
let nonce = 0

const closed = (tag = `n${nonce++}`) => `before ${tag}\n\n\`\`\`crow-widget\n{"v":1}\n\`\`\`\n\nafter`
const open = (tag = `n${nonce++}`) => `before ${tag}\n\n\`\`\`crow-widget\n{"v":1`

type Impl = (args: { body: string; lang: string; open: boolean; t: unknown; width?: number }) => unknown

const mount = (impl: Impl) => {
  const failed = vi.spyOn(extensionHost, 'slotFailed').mockImplementation(() => {})

  vi.spyOn(extensionHost, 'slotFor').mockImplementation(id =>
    id === 'markdown.fence' ? { extId: 'test', impl } : undefined
  )

  return failed
}

afterEach(() => {
  vi.restoreAllMocks()
})

describe('markdown.fence slot', () => {
  it('no extension: a fence is the code block (the slot is a no-op)', () => {
    const out = renderPlain(md(closed()))

    expect(out).toContain('─ crow-widget')
    expect(out).toContain('{"v":1}')
  })

  it('a node from the extension replaces the code block and gets lang, body, width, theme', () => {
    const seen: Array<Parameters<Impl>[0]> = []

    mount(args => {
      seen.push(args)

      return React.createElement(Text, null, 'DRAWN BY EXTENSION')
    })

    const out = renderPlain(md(closed()))

    expect(out).toContain('DRAWN BY EXTENSION')
    expect(out).not.toContain('─ crow-widget')
    expect(out).not.toContain('{"v":1}')
    expect(out).toContain('before')
    expect(out).toContain('after')
    expect(seen).toHaveLength(1)
    expect(seen[0]).toMatchObject({ body: '{"v":1}', lang: 'crow-widget', open: false })
    expect(seen[0]!.t).toBe(DEFAULT_THEME)
  })

  it('null from the extension keeps the code block', () => {
    mount(() => null)

    const withNull = renderPlain(md(closed('tag-null')))

    vi.restoreAllMocks()

    const without = renderPlain(md(closed('tag-none')))

    expect(withNull.replaceAll('tag-null', 'tag-none')).toBe(without)
  })

  it('a throwing extension falls back to the code block and is reported to the host', () => {
    const failed = mount(() => {
      throw new Error('boom')
    })

    const out = renderPlain(md(closed()))

    expect(out).toContain('─ crow-widget')
    expect(out).toContain('{"v":1}')
    expect(failed).toHaveBeenCalledWith('markdown.fence', 'boom')
  })

  it('an answer that is not a node or null is rejected and the code block is drawn', () => {
    const failed = mount(() => 'just a string')

    expect(renderPlain(md(closed()))).toContain('─ crow-widget')
    expect(failed).toHaveBeenCalled()
  })

  it('an unfinished fence is not offered outside streaming: a finished turn draws it as code', () => {
    const impl = vi.fn(() => React.createElement(Text, null, 'LOADING'))

    mount(impl)

    const out = renderPlain(md(open()))

    expect(impl).not.toHaveBeenCalled()
    expect(out).toContain('─ crow-widget')
    expect(out).toContain('{"v":1')
  })

  it('an unfinished fence is offered with open: true while streaming', () => {
    const seen: boolean[] = []

    mount(args => {
      seen.push(args.open)

      return React.createElement(Text, null, 'LOADING')
    })

    const out = renderPlain(md(open(), { streaming: true }))

    expect(seen).toEqual([true])
    expect(out).toContain('LOADING')
    expect(out).not.toContain('{"v":1')
  })

  it('StreamingMd offers the unfinished tail fence and the closed one with their flag', () => {
    const seen: boolean[] = []

    mount(args => {
      seen.push(args.open)

      return React.createElement(Text, null, args.open ? 'LOADING' : 'WIDGET')
    })

    const unfinished = renderPlain(React.createElement(StreamingMd, { t: DEFAULT_THEME, text: open() }))
    const finished = renderPlain(React.createElement(StreamingMd, { t: DEFAULT_THEME, text: closed() }))

    expect(unfinished).toContain('LOADING')
    expect(finished).toContain('WIDGET')
    expect(seen).toContain(true)
    expect(seen).toContain(false)
  })

  it('other languages reach the extension too, which may decline them', () => {
    const langs: string[] = []

    mount(args => {
      langs.push(args.lang)

      return null
    })

    renderPlain(md('```python\nprint(1)\n```'))

    expect(langs).toEqual(['python'])
  })
})

// Core owns the boundary and the cache; these cases are about what core does with a bad or changing extension.
const Bomb = () => {
  throw new Error('render boom')
}

describe('markdown.fence slot: render-time failure', () => {
  it('a returned element that throws while rendering draws the code block, keeps the text after it and reports', () => {
    const failed = mount(() => React.createElement(Bomb))

    const out = renderPlain(md(closed('tag-bomb')))

    expect(out).toContain('before tag-bomb')
    expect(out).toContain('─ crow-widget')
    expect(out).toContain('{"v":1}')
    expect(out).toContain('after')
    expect(failed).toHaveBeenCalledWith('markdown.fence', 'render: render boom')
  })
})

describe('markdown.fence slot: the render cache follows the slot state', () => {
  const withEpoch = (impl: Impl | null) => {
    let epoch = 0

    vi.spyOn(extensionHost, 'slotEpoch').mockImplementation(() => epoch)
    vi.spyOn(extensionHost, 'slotFailed').mockImplementation(() => {})
    vi.spyOn(extensionHost, 'slotFor').mockImplementation(id =>
      id === 'markdown.fence' && impl ? { extId: 'test', impl } : undefined
    )

    return {
      mountNow: (next: Impl | null) => {
        impl = next
        epoch += 1
      }
    }
  }

  it('an extension mounted after a render shows on the next render of the same text', () => {
    const slot = withEpoch(null)
    const text = closed('tag-mount')

    expect(renderPlain(md(text))).toContain('─ crow-widget')
    slot.mountNow(() => React.createElement(Text, null, 'WIDGET NOW'))
    expect(renderPlain(md(text))).toContain('WIDGET NOW')
  })

  it('a slot switched off after a render stops showing the cached widget', () => {
    const slot = withEpoch(() => React.createElement(Text, null, 'WIDGET'))
    const text = closed('tag-off')

    expect(renderPlain(md(text))).toContain('WIDGET')
    slot.mountNow(null)
    const out = renderPlain(md(text))

    expect(out).not.toContain('WIDGET')
    expect(out).toContain('─ crow-widget')
  })
})

describe('markdown.fence slot: the real health machinery', () => {
  const DEFS: Record<string, SlotDef> = {
    'markdown.fence': {
      file: 'ui-tui/src/components/markdown.tsx',
      host: [],
      kind: 'fn',
      props: 1,
      summary: 'x',
      symbols: ['fenceSlot']
    }
  }

  const HASH = 'a'.repeat(64)

  const bindFake = async (impl: Impl) => {
    const h = createFakeHost({ slotDefs: DEFS, upstream: { 'markdown.fence': HASH } })

    await h.activate(
      { activate: (api: any) => api.slots.register('markdown.fence', impl), sdkVersion: 1 },
      { slots: [{ expectUpstream: HASH, id: 'markdown.fence', props: 1, reason: 'r', upstreamCommit: 'abcdef0123' }] }
    )

    vi.spyOn(extensionHost, 'slotFor').mockImplementation(id => h.host.slotFor(id))
    vi.spyOn(extensionHost, 'slotFailed').mockImplementation((id, m, o) => h.host.slotFailed(id, m, o))
    vi.spyOn(extensionHost, 'slotEpoch').mockImplementation(() => h.host.slotEpoch())
    vi.spyOn(extensionHost, 'subscribeSlots').mockImplementation(l => h.host.subscribeSlots(l))

    return h
  }

  it('a slow extension is counted per call and switched off after three; the code block then returns', async () => {
    const impl = vi.fn(() => React.createElement(Text, null, 'SLOW WIDGET'))
    const h = await bindFake(impl)
    let clock = 0

    vi.spyOn(performance, 'now').mockImplementation(() => (clock += 900))

    const outs = [0, 1, 2, 3].map(n => renderPlain(md(closed(`tag-slow${n}`))))

    expect(impl).toHaveBeenCalledTimes(3)
    expect(h.runtime.slotRows()[0]?.status).toBe('disabled-after-errors')
    expect(outs.slice(0, 3).every(o => o.includes('SLOW WIDGET'))).toBe(true)
    expect(outs[3]).toContain('─ crow-widget')
    expect(outs[3]).not.toContain('SLOW WIDGET')
  })

  it('a render-time throw counts toward the same switch-off and a cached widget is not kept', async () => {
    const h = await bindFake(() => React.createElement(Bomb))

    const text = closed('tag-bomb-health')

    ;[0, 1, 2].forEach(() => renderPlain(md(text)))
    expect(h.runtime.slotRows()[0]?.status).toBe('disabled-after-errors')
    expect(renderPlain(md(text))).toContain('─ crow-widget')
  })
})
