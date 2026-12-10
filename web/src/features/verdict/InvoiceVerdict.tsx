import { VerdictError, VerdictPanel, VerdictPanelSkeleton } from './components/VerdictPanel'
import { useInvoiceVerdict } from './hooks/useInvoiceVerdict'

/** The verdict for one invoice: the panel the inbox opens beside its table. */
export function InvoiceVerdict({ invoiceId }: { invoiceId: string }) {
  const state = useInvoiceVerdict(invoiceId)
  if (state.status === 'loading') return <VerdictPanelSkeleton />
  if (state.status === 'error') return <VerdictError message={state.message} onRetry={state.retry} />
  return <VerdictPanel verdict={state.verdict} />
}
