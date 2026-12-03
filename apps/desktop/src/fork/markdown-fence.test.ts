import { describe, expect, it, vi } from 'vitest'

import type { Contribution } from '@/contrib/types'

import { claimsFence, isOpenFence, MARKDOWN_FENCE_AREA, openFenceOf, resolveFence } from './markdown-fence'

const ctx = { body: 'b', lang: 'Crow-Widget', open: false, sessionId: null, streaming: false }
const c = (render: unknown, lang: unknown = 'crow-widget', id = 'x'): Contribution => ({ area: MARKDOWN_FENCE_AREA, data: { lang, render }, id })

describe('resolveFence', () => {
  it('matches the language case-insensitively, one or a list, and needs a render function', () => {
    expect(claimsFence(c(() => 1), 'CROW-WIDGET')).toBe(true)
    expect(claimsFence(c(() => 1, ['a', 'crow-widget']), 'crow-widget')).toBe(true)
    expect(claimsFence(c(() => 1, 'a'), 'crow-widget')).toBe(false)
    expect(claimsFence(c('nope'), 'crow-widget')).toBe(false)
    expect(claimsFence({ data: undefined }, 'crow-widget')).toBe(false)
  })

  it('answers the first node and skips null, empty answers and a throw', () => {
    vi.spyOn(console, 'warn').mockImplementation(() => undefined)

    const out = resolveFence(
      [c(() => null, 'crow-widget', '1'), c(() => false, 'crow-widget', '2'), c(() => { throw new Error('t') }, 'crow-widget', '3'), c(() => 'node', 'crow-widget', '4'), c(() => 'later', 'crow-widget', '5')],
      ctx
    )

    expect(out).toBe('node')
    expect(resolveFence([c(() => null)], ctx)).toBeNull()
    expect(resolveFence([], ctx)).toBeNull()
  })
})

describe('openFenceOf', () => {
  it('finds the fence the text ends inside, with its language and body', () => {
    expect(openFenceOf('a\n\n```crow-widget\n{"v":1,\n"t"')).toEqual({ body: '{"v":1,\n"t"', lang: 'crow-widget' })
    expect(openFenceOf('```svg\n<svg>')).toEqual({ body: '<svg>', lang: 'svg' })
    expect(openFenceOf('~~~Py\nx')).toEqual({ body: 'x', lang: 'py' })
  })

  it('is null when every fence closed, and honours the fence length and character', () => {
    expect(openFenceOf('```a\nx\n```')).toBeNull()
    expect(openFenceOf('````a\n```\nx\n````')).toBeNull()
    expect(openFenceOf('````a\n```\nx')).toEqual({ body: '```\nx', lang: 'a' })
    expect(openFenceOf('```a\n~~~\nx')).toEqual({ body: '~~~\nx', lang: 'a' })
    expect(openFenceOf('inline ```code``` here')).toBeNull()
    expect(openFenceOf('```a\r\nx\r\n```\r\n')).toBeNull()
  })

  it('matches a block only while it is the open one', () => {
    const text = '```crow-widget\n{"v":1}\n```\n\n```crow-widget\n{"v"'
    expect(isOpenFence(text, 'crow-widget', '{"v"\n')).toBe(true)
    expect(isOpenFence(text, 'crow-widget', '{"v":1}')).toBe(false)
    expect(isOpenFence(text, 'svg', '{"v"')).toBe(false)
  })
})

describe('openFenceOf cost', () => {
  const t = (text: string) => {
    const t0 = performance.now()
    openFenceOf(text)

    return performance.now() - t0
  }

  it('stays linear on a long line with a late backtick', () => {
    expect(t('```' + 'a'.repeat(100_000) + '`')).toBeLessThan(250)
    expect(t('```' + ' '.repeat(100_000) + '`')).toBeLessThan(250)
    expect(t('```a' + ' b'.repeat(50_000) + '`')).toBeLessThan(250)
  })

  it('still reads the language and ignores a fence line with a backtick in its info', () => {
    expect(openFenceOf('```crow-widget {"a":1}\nbody')).toEqual({ body: 'body', lang: 'crow-widget' })
    expect(openFenceOf('``` a`b\nbody')).toBeNull()
    expect(openFenceOf('~~~ js `x`\nbody')).toBeNull()
  })
})
