import { EventEmitter } from 'node:events'
import { PassThrough } from 'node:stream'

import { renderSync } from '@hermes/ink'
import React from 'react'
import stripAnsi from 'strip-ansi'
import { describe, expect, it, vi } from 'vitest'

import { approvalAction, approvalStart, approvalSuggested } from '../components/prompts.js'
import { ApprovalPrompt } from '../components/prompts.js'
import { DEFAULT_THEME } from '../theme.js'
import type { ApprovalReq } from '../types.js'

class FakeInput extends EventEmitter {
  chunks: string[] = []
  isRaw = false
  isTTY = true
  readableLength = 0
  ref = vi.fn()
  setEncoding = vi.fn()
  unref = vi.fn()

  read() {
    const next = this.chunks.shift() ?? null
    this.readableLength = this.chunks.length

    return next
  }

  send(chunk: string) {
    this.chunks.push(chunk)
    this.readableLength = this.chunks.length
    this.emit('readable')
  }

  setRawMode = vi.fn((enabled: boolean) => {
    this.isRaw = enabled
  })
}

const settle = (ms = 30) => new Promise(resolve => setTimeout(resolve, ms))

const ENTER = '\r'
const DOWN = '\x1b[B'
const UP = '\x1b[A'
const ESC = '\x1b'
const ARMED_LINE = 'Enter again to grant always (Esc to cancel)'

const baseReq: ApprovalReq = { command: 'git push', description: 'push', requestId: 'r1' }

const mount = async (req: ApprovalReq) => {
  const onChoice = vi.fn()
  const stdin = new FakeInput()
  const stdout = Object.assign(new PassThrough(), { columns: 80, isTTY: false, rows: 40 })
  const frames: string[] = []
  stdout.on('data', chunk => frames.push(chunk.toString()))

  const instance = renderSync(
    <ApprovalPrompt cols={80} onChoice={onChoice} onTell={vi.fn()} req={req} t={DEFAULT_THEME} />,
    {
      patchConsole: false,
      stdin: stdin as unknown as NodeJS.ReadStream,
      stdout: stdout as unknown as NodeJS.WriteStream
    }
  )

  await settle()

  return {
    frames,
    onChoice,
    press: async (key: string, wait = 30) => {
      frames.length = 0
      stdin.send(key)
      await settle(wait)
    },
    selected: () => /▸ (\d)\./.exec(stripAnsi(frames.join('')))?.[1],
    stop: () => {
      instance.unmount()
      instance.cleanup()
    },
    text: () => stripAnsi(frames.join(''))
  }
}

describe('approvalSuggested / approvalStart (pure)', () => {
  it('absent_changes_nothing: no suggestion starts on the first row', () => {
    expect(approvalSuggested(baseReq)).toBeUndefined()
    expect(approvalStart(baseReq)).toBe(0)
  })

  it('reads once, session and always when the card offers them', () => {
    expect(approvalSuggested({ ...baseReq, suggested: 'once' })).toBe('once')
    expect(approvalSuggested({ ...baseReq, suggested: 'session' })).toBe('session')
    expect(approvalSuggested({ ...baseReq, suggested: 'always' })).toBe('always')
    expect(approvalStart({ ...baseReq, suggested: 'session' })).toBe(1)
    expect(approvalStart({ ...baseReq, suggested: 'always' })).toBe(2)
  })

  it('ignores a choice the card does not offer', () => {
    expect(approvalSuggested({ ...baseReq, allowPermanent: false, suggested: 'always' })).toBeUndefined()
    expect(approvalSuggested({ ...baseReq, smartDenied: true, suggested: 'session' })).toBeUndefined()
    expect(approvalSuggested({ ...baseReq, choices: ['once', 'deny'], suggested: 'always' })).toBeUndefined()
    expect(approvalStart({ ...baseReq, choices: ['once', 'deny'], suggested: 'always' })).toBe(0)
  })

  it('ignores deny, tell, unknown words and non-strings', () => {
    for (const bad of ['deny', 'tell', 'ONCE', '', 'sometimes', 3, null, {}] as unknown[]) {
      expect(approvalSuggested({ ...baseReq, suggested: bad as never })).toBeUndefined()
      expect(approvalStart({ ...baseReq, suggested: bad as never })).toBe(0)
    }
  })

  it('keeps the numbering when the choices are cut: the index is the row, not the choice', () => {
    expect(approvalStart({ ...baseReq, allowPermanent: false, suggested: 'session' })).toBe(1)
    expect(approvalStart({ ...baseReq, choices: ['session', 'always', 'deny'], suggested: 'always' })).toBe(1)
  })
})

describe('approvalAction guard (pure)', () => {
  const opts = ['once', 'session', 'always', 'deny', 'tell'] as const

  it('is today when no guard is given', () => {
    expect(approvalAction('', { return: true }, 2, opts)).toEqual({ kind: 'choose', choice: 'always' })
  })

  it('arms on the first Enter over the guarded choice, grants on the second', () => {
    expect(approvalAction('', { return: true }, 2, opts, 'always', false)).toEqual({ kind: 'arm' })
    expect(approvalAction('', { return: true }, 2, opts, 'always', true)).toEqual({ kind: 'choose', choice: 'always' })
  })

  it('lets Enter on another row pick it at once', () => {
    expect(approvalAction('', { return: true }, 0, opts, 'always', false)).toEqual({ kind: 'choose', choice: 'once' })
  })

  it('a number key still picks directly, armed or not; Esc still denies', () => {
    expect(approvalAction('3', {}, 2, opts, 'always', false)).toEqual({ kind: 'choose', choice: 'always' })
    expect(approvalAction('1', {}, 2, opts, 'always', true)).toEqual({ kind: 'choose', choice: 'once' })
    expect(approvalAction('', { escape: true }, 2, opts, 'always', true)).toEqual({ kind: 'choose', choice: 'deny' })
  })
})

describe('ApprovalPrompt with a suggested choice', () => {
  it('absent_changes_nothing: starts on row 1, Enter picks it, no armed line', async () => {
    const h = await mount(baseReq)
    expect(h.selected()).toBe('1')
    expect(h.text()).not.toContain('Enter again')
    await h.press(ENTER)
    expect(h.onChoice).toHaveBeenCalledWith('once')
    h.stop()
  })

  it('once suggested: row 1 selected, first Enter picks it', async () => {
    const h = await mount({ ...baseReq, suggested: 'once' })
    expect(h.selected()).toBe('1')
    await h.press(ENTER)
    expect(h.onChoice).toHaveBeenCalledWith('once')
    h.stop()
  })

  it('session suggested: row 2 preselected, order unchanged, first Enter picks it', async () => {
    const h = await mount({ ...baseReq, suggested: 'session' })
    expect(h.selected()).toBe('2')
    expect(h.text()).toMatch(/1\. .*\n[\s\S]*2\. .*\n[\s\S]*3\. .*\n[\s\S]*4\. /)
    await h.press(ENTER)
    expect(h.onChoice).toHaveBeenCalledTimes(1)
    expect(h.onChoice).toHaveBeenCalledWith('session')
    h.stop()
  })

  it('always suggested: preselected, first Enter only arms and shows the line, second grants', async () => {
    const h = await mount({ ...baseReq, suggested: 'always' })
    expect(h.selected()).toBe('3')
    expect(h.text()).not.toContain(ARMED_LINE)

    await h.press(ENTER)
    expect(h.onChoice).not.toHaveBeenCalled()
    expect(h.text()).toContain(ARMED_LINE)

    await h.press(ENTER)
    expect(h.onChoice).toHaveBeenCalledTimes(1)
    expect(h.onChoice).toHaveBeenCalledWith('always')
    h.stop()
  })

  it('an arrow key clears the armed state', async () => {
    const h = await mount({ ...baseReq, suggested: 'always' })
    await h.press(ENTER)
    expect(h.text()).toContain(ARMED_LINE)

    await h.press(UP)
    expect(h.selected()).toBe('2')
    expect(h.text()).not.toContain(ARMED_LINE)

    await h.press(DOWN)
    expect(h.selected()).toBe('3')
    await h.press(ENTER)
    expect(h.onChoice).not.toHaveBeenCalled()
    expect(h.text()).toContain(ARMED_LINE)
    h.stop()
  })

  it('a number key picks directly while armed, as today', async () => {
    const h = await mount({ ...baseReq, suggested: 'always' })
    await h.press(ENTER)
    await h.press('1')
    expect(h.onChoice).toHaveBeenCalledTimes(1)
    expect(h.onChoice).toHaveBeenCalledWith('once')
    h.stop()
  })

  it('a number key picks always directly without arming', async () => {
    const h = await mount({ ...baseReq, suggested: 'always' })
    await h.press('3')
    expect(h.onChoice).toHaveBeenCalledWith('always')
    h.stop()
  })

  it('Esc denies, armed or not', async () => {
    const h = await mount({ ...baseReq, suggested: 'always' })
    await h.press(ENTER)
    // A lone ESC byte waits for the terminal's escape-sequence timeout before it is read as Esc.
    await h.press(ESC, 300)
    expect(h.onChoice).toHaveBeenCalledWith('deny')
    h.stop()
  })

  it('a suggestion the card does not offer is ignored: row 1, Enter picks it', async () => {
    const h = await mount({ ...baseReq, allowPermanent: false, suggested: 'always' })
    expect(h.selected()).toBe('1')
    await h.press(ENTER)
    expect(h.onChoice).toHaveBeenCalledWith('once')
    h.stop()
  })

  it('an unknown suggested value is ignored', async () => {
    const h = await mount({ ...baseReq, suggested: 'deny' as never })
    expect(h.selected()).toBe('1')
    expect(h.text()).not.toContain('Enter again')
    h.stop()
  })
})
