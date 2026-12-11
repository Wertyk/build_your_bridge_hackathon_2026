import type { Batch } from '@/data/types'

import { BatchApproval } from './components/BatchApproval'
import { type BatchInvoice, useApproveBatch } from './hooks/useApproveBatch'

export function ExistingBatchApproval({ batch, invoices, onBatchChanged, initiallyOpen }: {
  batch: Batch
  invoices: BatchInvoice[]
  onBatchChanged?: () => void
  initiallyOpen?: boolean
}) {
  const approval = useApproveBatch(invoices, [], batch, onBatchChanged, initiallyOpen)
  return <BatchApproval approval={approval} />
}
