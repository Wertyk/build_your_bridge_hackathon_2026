import { VerdictError, VerdictPanel, VerdictPanelSkeleton } from './components/VerdictPanel'
import { useInvoiceVerdict } from './hooks/useInvoiceVerdict'

/** The verdict for one invoice: the panel the inbox opens beside its table. */
export function InvoiceVerdict({ invoiceId, fileName }: { invoiceId: string; fileName?: string }) {
  const state = useInvoiceVerdict(invoiceId, fileName)
  if (state.status === 'loading') return <VerdictPanelSkeleton />
  if (state.status === 'error') return <VerdictError message={state.message} onRetry={state.retry} />
  return <VerdictPanel verdict={state.verdict} sandbox={state.sandbox} />
}
