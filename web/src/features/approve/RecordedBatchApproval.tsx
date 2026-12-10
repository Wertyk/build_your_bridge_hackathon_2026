import type { Batch } from '@/data/types'

import { BatchApproval } from './components/BatchApproval'
import { type BatchInvoice, useApproveBatch } from './hooks/useApproveBatch'

export function RecordedBatchApproval({ batch, invoices }: { batch: Batch; invoices: BatchInvoice[] }) {
  const approval = useApproveBatch(invoices, [], batch)
  return <BatchApproval approval={approval} />
}
