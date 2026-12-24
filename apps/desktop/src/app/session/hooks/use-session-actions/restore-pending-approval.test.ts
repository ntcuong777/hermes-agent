// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'

import { $gateway } from '@/store/gateway'
import { clearAllPrompts, sessionApprovalRequests } from '@/store/prompts'
import type { SessionResumeResult } from '@/types/hermes'

import { restorePendingApproval } from './restore-pending-approval'

const resumed = (pending: Record<string, unknown>) => ({ pending_approval: pending }) as unknown as SessionResumeResult

afterEach(() => {
  clearAllPrompts()
  $gateway.set(null)
})

describe('restorePendingApproval', () => {
  it('still restores the cards the sender lists when the snapshot entry names no folder', async () => {
    // A snapshot carries one pending approval. An entry that names no folder parks no card, and
    // the sender's `approval.pending` list is still asked for the cards that do name one.
    $gateway.set({
      request: async (method: string) =>
        method === 'approval.pending'
          ? { approvals: [{ access: 'read', kind: 'access', path: '/srv/data', request_id: 'sandbox-card-2' }] }
          : {}
    } as never)

    expect(restorePendingApproval(resumed({ kind: 'access', request_id: 'sandbox-card-1' }), 's1')).toBe(false)

    await vi.waitFor(() =>
      expect(sessionApprovalRequests('s1').get()).toMatchObject([
        { kind: 'access', requestId: 'sandbox-card-2', target: { access: 'read', path: '/srv/data' } }
      ])
    )
  })

  it('restores a folder card with its kind, folder, access level and risk line', () => {
    const pending = {
      access: 'read',
      choices: ['once', 'always', 'deny'],
      command: '',
      description: 'Allow read access to C:\\ref',
      kind: 'access',
      path: 'C:\\ref',
      request_id: 'sandbox-card-1',
      risk: 'The agent can read every file in this folder.'
    }

    // The return value says whether the session's TURN waits on the approval. A folder card marks
    // its session by being parked, so it does not raise the turn's flag (which nothing would lower
    // once the card is answered).
    expect(restorePendingApproval(resumed(pending), 's1')).toBe(false)
    expect(sessionApprovalRequests('s1').get()).toEqual([
      expect.objectContaining({
        kind: 'access',
        requestId: 'sandbox-card-1',
        risk: 'The agent can read every file in this folder.',
        target: { access: 'read', path: 'C:\\ref' }
      })
    ])
  })

  it('restores a command approval and says that the turn waits on it', () => {
    const pending = { command: 'rm -rf build', description: 'delete the build folder', request_id: 'apr-1' }

    expect(restorePendingApproval(resumed(pending), 's1')).toBe(true)
    expect(sessionApprovalRequests('s1').get()).toEqual([
      expect.objectContaining({ command: 'rm -rf build', requestId: 'apr-1' })
    ])
  })

  // A job card names no folder or site and is still a card: its turn's tool call waits on it.
  it('restores a new-job card and says that the turn waits on it', () => {
    const pending = { description: 'Every day at 9am: summarise my inbox', kind: 'schedule', request_id: 'apr-2' }

    expect(restorePendingApproval(resumed(pending), 's1')).toBe(true)
    expect(sessionApprovalRequests('s1').get()).toEqual([
      expect.objectContaining({ kind: 'schedule', requestId: 'apr-2' })
    ])
  })
})

describe('restorePendingApproval suggested', () => {
  const base = { command: 'git push', description: 'push', request_id: 'apr-9' }

  it('absent_changes_nothing: no suggested key on the restored card', () => {
    restorePendingApproval(resumed(base), 's1')

    expect(sessionApprovalRequests('s1').get()[0]).not.toHaveProperty('suggested')
  })

  it('restores a valid suggestion and drops an invalid one', () => {
    restorePendingApproval(resumed({ ...base, suggested: 'session' }), 's1')
    expect(sessionApprovalRequests('s1').get()[0]).toMatchObject({ suggested: 'session' })

    clearAllPrompts()
    restorePendingApproval(resumed({ ...base, suggested: 'forever' }), 's1')
    expect(sessionApprovalRequests('s1').get()[0]).not.toHaveProperty('suggested')
  })
})

describe('approval.pending replay suggested', () => {
  it('keeps a valid suggestion on a card the sender lists, drops an invalid one', async () => {
    $gateway.set({
      request: async (method: string) =>
        method === 'approval.pending'
          ? {
              approvals: [
                { command: 'a', request_id: 'list-1', suggested: 'always' },
                { command: 'b', request_id: 'list-2', suggested: 'deny' },
                { command: 'c', request_id: 'list-3' }
              ]
            }
          : {}
    } as never)

    restorePendingApproval(resumed({ command: 'z', description: 'z', request_id: 'snap-1' }), 's1')

    await vi.waitFor(() => expect(sessionApprovalRequests('s1').get().length).toBeGreaterThanOrEqual(3))
    const byId = Object.fromEntries(sessionApprovalRequests('s1').get().map(r => [r.requestId, r]))

    expect(byId['list-1']).toMatchObject({ suggested: 'always' })
    expect(byId['list-2']).not.toHaveProperty('suggested')
    expect(byId['list-3']).not.toHaveProperty('suggested')
  })
})
