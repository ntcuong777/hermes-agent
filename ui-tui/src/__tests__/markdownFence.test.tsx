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
import { extensionHost } from '../sdk/ext/host.js'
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
    stderr: stderr as NodeJS.WriteStream,
    stdin: stdin as NodeJS.ReadStream,
    stdout: stdout as NodeJS.WriteStream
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
