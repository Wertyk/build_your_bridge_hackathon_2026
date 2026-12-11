import type { Invoice } from '@/data/types'
import { VerdictError, VerdictNotFound, VerdictPanel, VerdictPanelSkeleton } from './components/VerdictPanel'
import { useInvoiceVerdict } from './hooks/useInvoiceVerdict'

/** The verdict for one invoice: the panel the inbox opens beside its table. */
export function InvoiceVerdict({ invoiceId, fileName, currentStatus }: { invoiceId: string; fileName?: string; currentStatus?: Invoice['status'] }) {
  const state = useInvoiceVerdict(invoiceId, fileName, currentStatus)
  if (state.status === 'loading') return <VerdictPanelSkeleton />
  if (state.status === 'not-found') return <VerdictNotFound />
  if (state.status === 'error') return <VerdictError message={state.message} onRetry={state.retry} />
  return <VerdictPanel verdict={state.verdict} sandbox={state.sandbox} onCopyEvidence={state.copyEvidence} copyMessage={state.copyMessage} />
}
