import { cleanup, render, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { registry } from '@/contrib/registry'
import { MARKDOWN_FENCE_AREA, type MarkdownFenceContext } from '@/fork/markdown-fence'

import { MarkdownTextContent } from './markdown-text'

// The `markdown.fences` seam (C243): a claimed fence language is drawn by the plugin, everything else is stock.

const WIDGET = '```crow-widget\n{"v":1}\n```'
const disposers: Array<() => void> = []

const claim = (render: (ctx: MarkdownFenceContext) => unknown, lang: string | string[] = 'crow-widget', id = 'test:fence') =>
  disposers.push(registry.register({ area: MARKDOWN_FENCE_AREA, data: { lang, render }, id }))

const stock = (c: HTMLElement) => c.querySelector('[data-slot="code-card"]')

afterEach(() => {
  cleanup()
  disposers.splice(0).forEach(d => d())
  vi.restoreAllMocks()
})

describe('markdown.fences seam', () => {
  it('leaves every fence as the stock block with no claimant, or a claimant for another language', async () => {
    const none = render(<MarkdownTextContent isRunning={false} text={WIDGET} />)
    await waitFor(() => expect(stock(none.container)).not.toBeNull())
    const html = none.container.innerHTML
    none.unmount()

    claim(() => <p>never</p>, 'other')
    const other = render(<MarkdownTextContent isRunning={false} text={WIDGET} />)
    await waitFor(() => expect(stock(other.container)).not.toBeNull())
    expect(other.container.innerHTML).toBe(html)
  })

  it('draws the claimant node instead of the code block, with the fence context', async () => {
    const seen: MarkdownFenceContext[] = []

    claim(ctx => {
      seen.push(ctx)

      return <p data-testid="mine">{ctx.body}</p>
    }, ['CROW-WIDGET'])
    const { container } = render(<MarkdownTextContent isRunning={false} text={WIDGET} />)
    await waitFor(() => expect(container.querySelector('[data-testid="mine"]')?.textContent).toBe('{"v":1}'))
    expect(stock(container)).toBeNull()
    expect(seen.at(-1)).toMatchObject({ lang: 'crow-widget', open: false, streaming: false })
  })

  it('falls back to the code block on null, undefined and a throw, and asks the next claimant first', async () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => undefined)

    claim(() => null, 'crow-widget', 'test:a')
    claim(() => undefined, 'crow-widget', 'test:b')
    claim(() => {
      throw new Error('boom')
    }, 'crow-widget', 'test:c')
    const { container } = render(<MarkdownTextContent isRunning={false} text={WIDGET} />)
    await waitFor(() => expect(stock(container)).not.toBeNull())
    expect(warn).toHaveBeenCalled()

    claim(() => <p data-testid="late">ok</p>, 'crow-widget', 'test:d')
    await waitFor(() => expect(container.querySelector('[data-testid="late"]')).not.toBeNull())
    expect(stock(container)).toBeNull()
  })

  it('catches a render-time throw of the returned node and draws the code block', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => undefined)

    const Bad = () => {
      throw new Error('render boom')
    }

    claim(() => <Bad />)
    const { container } = render(<MarkdownTextContent isRunning={false} text={`before\n\n${WIDGET}\n\nafter`} />)
    await waitFor(() => expect(stock(container)).not.toBeNull())
    expect(container.textContent).toContain('before')
    expect(container.textContent).toContain('after')
  })

  it('marks the fence still being written as open, a closed one in a streaming message as not', async () => {
    const seen: MarkdownFenceContext[] = []

    claim(ctx => {
      seen.push(ctx)

      return <p data-testid="mine">{ctx.open ? 'loading' : 'done'}</p>
    })

    const text = `${WIDGET}\n\nmiddle\n\n\`\`\`crow-widget\n{"v":1,"ti`
    const { container, rerender } = render(<MarkdownTextContent isRunning text={text} />)
    await waitFor(() => expect([...container.querySelectorAll('[data-testid="mine"]')].map(n => n.textContent)).toEqual(['done', 'loading']))
    expect(seen.some(c => c.open && c.streaming && c.body.startsWith('{"v":1,"ti'))).toBe(true)

    // The stream ends without a closing fence: not open any more, and a claimant that declines leaves a code block.
    claim(ctx => (ctx.open ? null : null), 'crow-widget', 'test:z')
    rerender(<MarkdownTextContent isRunning={false} text={text} />)
    await waitFor(() => expect(seen.at(-1)?.open).toBe(false))
  })
})
