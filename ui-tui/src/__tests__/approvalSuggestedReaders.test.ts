import { beforeEach, describe, expect, it, vi } from 'vitest'

import { createServerRequestHandler } from '../app/createServerRequestHandler.js'
import { openCanonicalApproval } from '../app/gatewayCanonicalEvents.js'
import { getOverlayState, resetOverlayState } from '../app/overlayStore.js'
import { suggestedChoice } from '../lib/approvalSuggested.js'

const rpcApproval = (params: Record<string, unknown>) =>
  createServerRequestHandler({ ringPromptBell: vi.fn(), setStatus: vi.fn() })({
    fail: vi.fn(),
    id: 'srq-1',
    method: 'approval',
    params,
    respond: vi.fn()
  })

const canonicalApproval = (payload: Record<string, unknown>) =>
  openCanonicalApproval(
    {
      payload: { execution_generation: 1, prompt_id: 'p1', ...payload },
      session_id: 's1',
      type: 'approval.request'
    } as never,
    vi.fn(),
    vi.fn()
  )

describe('suggestedChoice', () => {
  it('keeps once, session and always only', () => {
    expect(['once', 'session', 'always'].map(suggestedChoice)).toEqual(['once', 'session', 'always'])
    for (const bad of ['deny', 'tell', 'Once', '', 3, null, undefined, {}, ['once']]) {
      expect(suggestedChoice(bad)).toBeUndefined()
    }
  })
})

describe('approval payload readers carry suggested', () => {
  beforeEach(() => resetOverlayState())

  it('rpc request: absent_changes_nothing, no suggested key', () => {
    rpcApproval({ command: 'ls', description: 'd' })

    expect(getOverlayState().approval).not.toHaveProperty('suggested')
    expect(getOverlayState().approval?.suggested).toBeUndefined()
  })

  it('rpc request: a valid suggestion reaches the overlay, next to choices', () => {
    rpcApproval({
      choices: ['once', 'session', 'always', 'deny'],
      command: 'ls',
      description: 'd',
      suggested: 'session'
    })

    expect(getOverlayState().approval).toMatchObject({
      choices: ['once', 'session', 'always', 'deny'],
      suggested: 'session'
    })
  })

  it('rpc request: an invalid suggestion and a null are dropped', () => {
    rpcApproval({ command: 'ls', description: 'd', suggested: 'deny' })
    expect(getOverlayState().approval?.suggested).toBeUndefined()

    rpcApproval({ command: 'ls', description: 'd', suggested: null })
    expect(getOverlayState().approval?.suggested).toBeUndefined()
  })

  it('canonical event: absent_changes_nothing, no suggested key', () => {
    canonicalApproval({ command: 'ls', description: 'd' })

    expect(getOverlayState().approval).not.toHaveProperty('suggested')
  })

  it('canonical event: a valid suggestion reaches the overlay, the shared control stays', () => {
    canonicalApproval({ choices: ['once', 'always', 'deny'], command: 'ls', description: 'd', suggested: 'always' })

    expect(getOverlayState().approval).toMatchObject({
      choices: ['once', 'always', 'deny'],
      sharedControl: { prompt_id: 'p1' },
      suggested: 'always'
    })
  })

  it('canonical event: an invalid suggestion is dropped', () => {
    canonicalApproval({ command: 'ls', description: 'd', suggested: 'forever' })

    expect(getOverlayState().approval?.suggested).toBeUndefined()
  })
})
