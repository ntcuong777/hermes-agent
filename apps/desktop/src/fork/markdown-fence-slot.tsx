/** fork: where a fenced block meets the `markdown.fences` area (C243; contract in `markdown-fence.ts`).
 *  `FenceSlot` wraps the stock block. With no contribution claiming the language it returns the stock block
 *  untouched (a fragment, no extra DOM, no message-text subscription); otherwise `ClaimedFence` asks the claimants
 *  and draws their node inside a boundary whose fallback is the stock block. */
import { useMessagePartText } from '@assistant-ui/react'
import { useStore } from '@nanostores/react'
import { type ReactNode, useMemo } from 'react'

import { useSessionView } from '@/app/chat/session-view'
import { RichBoundary } from '@/components/assistant-ui/embeds/rich-boundary'
import { type Contribution, useContributions } from '@/contrib'

import { claimsFence, isOpenFence, MARKDOWN_FENCE_AREA, resolveFence } from './markdown-fence'

interface FenceSlotProps {
  children: ReactNode
  code: string
  language?: string
  streaming: boolean
}

function ClaimedFence({
  children,
  claims,
  code,
  language,
  streaming
}: FenceSlotProps & { claims: readonly Contribution[]; language: string }) {
  // Only a claimed fence reads the message text (to tell the fence still being written from a closed one).
  const { text } = useMessagePartText()
  const view = useSessionView()
  const storedId = useStore(view.$storedId)
  const runtimeId = useStore(view.$runtimeId)
  const sessionId = storedId || runtimeId || null
  const open = streaming && isOpenFence(text, language, code)

  const node = useMemo(
    () => resolveFence(claims, { body: code.replace(/\n$/, ''), lang: language, open, sessionId, streaming }),
    [claims, code, language, open, sessionId, streaming]
  )

  if (node === null) {
    return <>{children}</>
  }

  return (
    <RichBoundary fallback={children} resetKey={`${language}\u0000${code}`} streaming={streaming}>
      {node}
    </RichBoundary>
  )
}

export function FenceSlot({ children, code, language, streaming }: FenceSlotProps) {
  const contributions = useContributions(MARKDOWN_FENCE_AREA)

  const claims = useMemo(
    () => (language ? contributions.filter(c => claimsFence(c, language)) : []),
    [contributions, language]
  )

  if (!language || claims.length === 0) {
    return <>{children}</>
  }

  return (
    <ClaimedFence claims={claims} code={code} language={language} streaming={streaming}>
      {children}
    </ClaimedFence>
  )
}
