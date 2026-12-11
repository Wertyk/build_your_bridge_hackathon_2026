import { ArrowLeft } from 'lucide-react'

import { AppShell } from '@/components/app-shell/AppShell'
import { OperatorControls } from '@/features/operator/OperatorControls'
import { useInvoiceVerdict } from '@/features/verdict/hooks/useInvoiceVerdict'
import { VerdictError, VerdictNotFound, VerdictPanel, VerdictPanelSkeleton } from '@/features/verdict/components/VerdictPanel'
import { usePageTitle } from '@/lib/usePageTitle'

/** One invoice's verdict on its own page. */
export function InvoicePage({ invoiceId }: { invoiceId: string }) {
  const state = useInvoiceVerdict(invoiceId)
  const title = state.status === 'ready' ? state.verdict.invoiceNumber : 'Invoice'
  usePageTitle(title)

  return (
    <AppShell current="inbox">
      <div className="flex-1 px-4 py-6 md:px-6 md:py-8">
        <header className="mb-4 flex max-w-3xl flex-wrap items-start justify-between gap-3">
          <div className="space-y-2">
            <a href="/app/" className="inline-flex items-center gap-1.5 text-sm text-info underline underline-offset-4"><ArrowLeft aria-hidden className="size-4" /> Inbox</a>
            <h1 className="text-2xl leading-[1.15] font-bold tracking-[-0.02em] wrap-anywhere [font-stretch:var(--headline-stretch)]">{title}</h1>
          </div>
          <OperatorControls />
        </header>
        <div className="max-w-[30rem] overflow-hidden rounded-md border bg-background wrap-anywhere">
          {state.status === 'loading' && <VerdictPanelSkeleton />}
          {state.status === 'not-found' && <VerdictNotFound />}
          {state.status === 'error' && <VerdictError message={state.message} onRetry={state.retry} />}
          {state.status === 'ready' && <VerdictPanel verdict={state.verdict} sandbox={state.sandbox} showIdentity={false} onCopyEvidence={state.copyEvidence} copyMessage={state.copyMessage} />}
        </div>
      </div>
    </AppShell>
  )
}
