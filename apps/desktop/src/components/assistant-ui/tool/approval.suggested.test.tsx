import { AssistantRuntimeProvider, type ThreadMessage, useExternalStoreRuntime } from '@assistant-ui/react'
import { cleanup, fireEvent, render as renderUi, screen, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'

import type { HermesGateway } from '@/hermes'
import { handleApprovalKey, releaseApprovalKey } from '@/lib/keybinds/approval-keys'
import { $gateway } from '@/store/gateway'
import { type ApprovalRequest, clearAllPrompts, setApprovalRequest } from '@/store/prompts'
import { rememberServerRequest, resetServerRequestsForTests } from '@/store/server-requests'
import { $activeSessionId } from '@/store/session'
import { stubMenuDomApis, stubResizeObserver } from '@/test/jsdom'

import { PendingApprovalStack } from './approval'

// A plugin may suggest once, session or always. The card highlights that choice (the primary button) and never
// answers it; the order of the buttons and the menu, Esc and the always confirm dialog stay as they are.

function Runtime({ children }: { children: ReactNode }) {
  const runtime = useExternalStoreRuntime<ThreadMessage>({ messages: [], isRunning: false, onNew: async () => {} })

  return <AssistantRuntimeProvider runtime={runtime}>{children}</AssistantRuntimeProvider>
}

const render = (children: ReactNode) => renderUi(<Runtime>{children}</Runtime>)

beforeAll(() => {
  stubMenuDomApis()
  stubResizeObserver()
})

beforeEach(() => {
  resetServerRequestsForTests()
  $gateway.set({ request: vi.fn().mockResolvedValue({ resolved: true }) } as unknown as HermesGateway)
})

afterEach(() => {
  cleanup()
  releaseApprovalKey()
  clearAllPrompts()
  resetServerRequestsForTests()
  $activeSessionId.set(null)
  $gateway.set(null)
})

function liveApproval() {
  const respond = vi.fn()
  rememberServerRequest({ fail: vi.fn(), id: 'srq-approval', method: 'approval', params: {}, respond })

  return respond
}

function setCommand(extra: Partial<ApprovalRequest> = {}) {
  $activeSessionId.set('sess-1')
  setApprovalRequest({
    command: 'git push origin main',
    description: 'push',
    requestId: 'apr-1',
    serverRequestId: 'srq-approval',
    sessionId: 'sess-1',
    ...extra
  })
}

function setAccess(extra: Partial<ApprovalRequest> = {}) {
  $activeSessionId.set('sess-1')
  setApprovalRequest({
    choices: ['once', 'always', 'deny'],
    command: '',
    description: 'Allow read and write access to /srv/repo',
    kind: 'access',
    requestId: 'sandbox-card-1',
    risk: 'The agent can change files in this folder.',
    serverRequestId: 'srq-approval',
    sessionId: 'sess-1',
    target: { access: 'read_write', path: '/srv/repo' },
    ...extra
  })
}

// The card's own action row, in order (the stack also draws a jump-to-approval button).
const buttonTexts = (root: ParentNode) =>
  Array.from(root.querySelectorAll<HTMLElement>('[data-slot="tool-approval-actions"] button')).map(b =>
    b.textContent?.replace('↵', '').trim()
  )
const menuTexts = async () => {
  fireEvent.keyDown(screen.getByRole('button', { name: /More approval options/ }), { key: 'Enter' })
  await screen.findAllByRole('menuitem')

  return screen.getAllByRole('menuitem').map(item => item.textContent?.trim())
}

describe('command card with a suggested choice', () => {
  it('absent_changes_nothing: Reject, Always allow… menu, Run; menu Session, Always, Reject', async () => {
    setCommand()
    const { container } = render(<PendingApprovalStack />)

    expect(buttonTexts(container)).toEqual(['Reject', 'Always allow…', 'Run'])
    expect(container.querySelector('[data-suggested]')).toBeNull()
    expect(await menuTexts()).toEqual(['Allow this session', 'Always allow…', 'Reject'])
  })

  it('once suggested: identical to absent, the primary stays Run', async () => {
    setCommand({ suggested: 'once' })
    const { container } = render(<PendingApprovalStack />)

    expect(buttonTexts(container)).toEqual(['Reject', 'Always allow…', 'Run'])
    expect(await menuTexts()).toEqual(['Allow this session', 'Always allow…', 'Reject'])
  })

  it('session suggested: the primary answers session; Run moves into the menu first', async () => {
    const respond = liveApproval()
    setCommand({ suggested: 'session' })
    const { container } = render(<PendingApprovalStack />)

    expect(buttonTexts(container)).toEqual(['Reject', '', 'Allow this session'])
    expect(container.querySelector('[data-approval-run][data-suggested="session"]')).not.toBeNull()
    expect(await menuTexts()).toEqual(['Run', 'Always allow…', 'Reject'])

    fireEvent.keyDown(container, { key: 'Escape' })
    fireEvent.click(container.querySelector('[data-approval-run]')!)
    await waitFor(() => expect(respond).toHaveBeenCalledWith({ choice: 'session' }))
  })

  it('always suggested: the primary opens the confirm dialog, it never answers by itself', async () => {
    const respond = liveApproval()
    setCommand({ suggested: 'always' })
    const { container } = render(<PendingApprovalStack />)

    expect(container.querySelector('[data-approval-run][data-suggested="always"]')).not.toBeNull()
    expect(await menuTexts()).toEqual(['Run', 'Allow this session', 'Reject'])
    fireEvent.keyDown(container, { key: 'Escape' })

    fireEvent.click(container.querySelector('[data-approval-run]')!)
    expect(await screen.findByText('Always allow this command?')).toBeTruthy()
    expect(respond).not.toHaveBeenCalled()

    fireEvent.click(screen.getByRole('button', { name: 'Always allow' }))
    await waitFor(() => expect(respond).toHaveBeenCalledWith({ choice: 'always' }))
  })

  it('always suggested: Enter on the card opens the dialog and does not grant', async () => {
    const respond = liveApproval()
    setCommand({ suggested: 'always' })
    render(<PendingApprovalStack />)

    handleApprovalKey(new KeyboardEvent('keydown', { cancelable: true, key: 'Enter' }))

    expect(await screen.findByText('Always allow this command?')).toBeTruthy()
    expect(respond).not.toHaveBeenCalled()
  })

  it('Esc still rejects', async () => {
    const respond = liveApproval()
    setCommand({ suggested: 'always' })
    render(<PendingApprovalStack />)

    handleApprovalKey(new KeyboardEvent('keydown', { cancelable: true, key: 'Escape' }))

    await waitFor(() => expect(respond).toHaveBeenCalledWith({ choice: 'deny' }))
  })

  it('a suggestion the card does not offer is ignored', () => {
    setCommand({ allowPermanent: false, suggested: 'always' })
    const { container } = render(<PendingApprovalStack />)

    expect(buttonTexts(container)).toEqual(['Reject', 'Always allow…', 'Run'])
    expect(container.querySelector('[data-suggested]')).toBeNull()
  })

  it('a smart-denied card ignores a session suggestion', () => {
    setCommand({ smartDenied: true, suggested: 'session' })
    const { container } = render(<PendingApprovalStack />)

    expect(buttonTexts(container)).toEqual(['Reject', 'Run'])
    expect(container.querySelector('[data-suggested]')).toBeNull()
  })

  it('an unknown value is ignored', () => {
    setCommand({ suggested: 'deny' as never })
    const { container } = render(<PendingApprovalStack />)

    expect(buttonTexts(container)).toEqual(['Reject', 'Always allow…', 'Run'])
    expect(container.querySelector('[data-suggested]')).toBeNull()
  })
})

describe('folder card with a suggested choice', () => {
  it('absent_changes_nothing: Deny, Always allow…, Allow, no highlight', () => {
    setAccess()
    const { container } = render(<PendingApprovalStack />)

    expect(buttonTexts(container)).toEqual(['Deny', 'Always allow…', 'Allow'])
    expect(container.querySelector('[data-suggested]')).toBeNull()
  })

  it('always suggested: same buttons in the same order, Always allow… is the highlighted one, the dialog stays', async () => {
    const respond = liveApproval()
    setAccess({ suggested: 'always' })
    const { container } = render(<PendingApprovalStack />)

    expect(buttonTexts(container)).toEqual(['Deny', 'Always allow…', 'Allow'])
    expect(container.querySelector('[data-suggested="always"]')?.textContent).toContain('Always allow…')

    fireEvent.click(screen.getByRole('button', { name: 'Always allow…' }))
    expect(await screen.findByRole('dialog')).toBeTruthy()
    expect(respond).not.toHaveBeenCalled()
  })

  it('once suggested: Allow is the highlighted one', () => {
    setAccess({ suggested: 'once' })
    const { container } = render(<PendingApprovalStack />)

    expect(container.querySelector('[data-suggested="once"]')?.textContent).toBe('Allow')
  })

  it('a session suggestion is not offered on a folder card: ignored', () => {
    setAccess({ suggested: 'session' })
    const { container } = render(<PendingApprovalStack />)

    expect(container.querySelector('[data-suggested]')).toBeNull()
  })
})
