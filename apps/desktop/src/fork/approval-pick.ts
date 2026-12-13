/** fork: the approvalCard slot pick (stage 8 build-time slot; decision D12 in fork/slot.ts). */
import { PendingApprovalStack as StockPendingApprovalStack } from '@/components/assistant-ui/tool/approval'
import { PendingApprovalStack as ForkPendingApprovalStack } from '@/fork/approval.fork'
import { forkSlot } from '@/fork/slot'

export const PendingApprovalStack = forkSlot(
  'approvalCard',
  StockPendingApprovalStack,
  ForkPendingApprovalStack,
  'd37f18916f5c7ab413241144ccface31f3d6696cbbec94f3c899c2d90e696278',
  'skip' // rule 6.9: the approval card never runs a copy written against a changed upstream card
)
