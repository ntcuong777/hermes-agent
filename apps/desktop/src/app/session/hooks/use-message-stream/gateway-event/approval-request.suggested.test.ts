// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { ScopedServerRequest } from '@/store/gateway'
import { clearAllPrompts, sessionApprovalRequests } from '@/store/prompts'
import { resetServerRequestsForTests } from '@/store/server-requests'

import { approval } from './approval-request'
import type { ServerRequestContext } from './server-request-context'

vi.mock('@/store/native-notifications', () => ({ dispatchNativeNotification: vi.fn() }))

const ctxFor = (params: Record<string, unknown>): ServerRequestContext =>
  ({
    deps: { sessionInterrupted: () => false, updateSessionState: vi.fn() },
    isActiveSession: true,
    request: {
      fail: vi.fn(),
      id: 'srq-1',
      method: 'approval',
      params,
      replayed: true,
      respond: vi.fn()
    } as unknown as ScopedServerRequest,
    sessionId: 's1'
  }) as unknown as ServerRequestContext

const parked = async () => {
  await vi.waitFor(() => expect(sessionApprovalRequests('s1').get()).toHaveLength(1))

  return sessionApprovalRequests('s1').get()[0]!
}

beforeEach(() => resetServerRequestsForTests())

afterEach(() => {
  clearAllPrompts()
  resetServerRequestsForTests()
})

describe('approval server request carries suggested', () => {
  it('absent_changes_nothing: the parked request has no suggested key', async () => {
    approval(ctxFor({ command: 'ls', description: 'd', request_id: 'a1' }))

    expect(await parked()).not.toHaveProperty('suggested')
  })

  it('a valid suggestion is parked next to the choices', async () => {
    approval(
      ctxFor({
        choices: ['once', 'always', 'deny'],
        command: 'ls',
        description: 'd',
        request_id: 'a1',
        suggested: 'always'
      })
    )

    expect(await parked()).toMatchObject({ choices: ['once', 'always', 'deny'], suggested: 'always' })
  })

  it('an invalid suggestion is dropped', async () => {
    approval(ctxFor({ command: 'ls', description: 'd', request_id: 'a1', suggested: 'deny' }))

    expect(await parked()).not.toHaveProperty('suggested')
  })
})
