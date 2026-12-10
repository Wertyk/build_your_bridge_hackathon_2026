import type { Batch } from '@/data/types'

import { BatchApproval } from './components/BatchApproval'
import { type BatchInvoice, useApproveBatch } from './hooks/useApproveBatch'

export function ExistingBatchApproval({ batch, invoices, onBatchChanged }: {
  batch: Batch
  invoices: BatchInvoice[]
  onBatchChanged?: () => void
}) {
  const approval = useApproveBatch(invoices, [], batch, onBatchChanged)
  return <BatchApproval approval={approval} />
}
