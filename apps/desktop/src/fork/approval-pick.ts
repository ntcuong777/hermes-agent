/** fork: the approvalCard slot pick (stage 8 build-time slot; decision D12 in fork/slot.ts). */
import { PendingApprovalStack as StockPendingApprovalStack } from '@/components/assistant-ui/tool/approval'
import { PendingApprovalStack as ForkPendingApprovalStack } from '@/fork/approval.fork'
import { forkSlot } from '@/fork/slot'

export const PendingApprovalStack = forkSlot(
  'approvalCard',
  StockPendingApprovalStack,
  ForkPendingApprovalStack,
  '49b77eba0a4861d9a3b292808210a0173b3b300f7137eceae4d9ca226125622c',
  'skip' // rule 6.9: the approval card never runs a copy written against a changed upstream card
)
