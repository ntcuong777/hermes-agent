/** fork: the approvalCard slot pick (stage 8 build-time slot; decision D12 in fork/slot.ts). */
import { PendingApprovalStack as StockPendingApprovalStack } from '@/components/assistant-ui/tool/approval'
import { PendingApprovalStack as ForkPendingApprovalStack } from '@/fork/approval.fork'
import { forkSlot } from '@/fork/slot'

export const PendingApprovalStack = forkSlot(
  'approvalCard',
  StockPendingApprovalStack,
  ForkPendingApprovalStack,
  '1fb95db65fa9298cbf86fe589b94d652fdbc290be703b1017f150fa2210fb997',
  'skip' // rule 6.9: the approval card never runs a copy written against a changed upstream card
)
