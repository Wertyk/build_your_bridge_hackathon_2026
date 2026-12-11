import { AppShell } from '@/components/app-shell/AppShell'
import { InboxEmpty, InboxError } from '@/features/inbox/components/InboxStatus'
import { InboxFilters, InboxTable, InboxTableSkeleton } from '@/features/inbox/components/InboxTable'
import { UploadInvoice } from '@/features/inbox/components/UploadInvoice'
import { useInbox, useInboxBatch } from '@/features/inbox/hooks/useInbox'
import { useUploadInvoice } from '@/features/inbox/hooks/useUploadInvoice'
import { OperatorControls } from '@/features/operator/OperatorControls'
import { usePageTitle } from '@/lib/usePageTitle'
import { InvoiceVerdict } from '@/features/verdict/InvoiceVerdict'

export function InboxPage() {
  usePageTitle('Inbox')
  const inbox = useInbox()
  const batch = useInboxBatch(inbox.status === 'ready' ? inbox.rows : [], inbox.retry)
  const upload = useUploadInvoice(inbox.addInvoice)
  const selected = inbox.status === 'ready' ? inbox.rows.find(({ id }) => id === inbox.selectedId) : undefined

  return (
    <AppShell current="inbox">
      <div className="px-4 pt-6 pb-8 md:px-6 md:pt-8">
        <header className="mb-4 flex flex-wrap items-center justify-between gap-x-6 gap-y-3">
          <h1 className="text-2xl leading-[1.15] font-bold tracking-[-0.02em] [font-stretch:var(--headline-stretch)]">
            Inbox
          </h1>
          <OperatorControls />
        </header>
        {upload.live && (
          <div className="mb-4"><UploadInvoice upload={upload} /></div>
        )}
        {inbox.status === 'loading' && <InboxTableSkeleton />}
        {inbox.status === 'empty' && <InboxEmpty />}
        {inbox.status === 'error' && <InboxError onRetry={inbox.retry} />}
        {inbox.status === 'ready' && <InboxFilters inbox={inbox} />}
        {inbox.status === 'ready' && !inbox.selectedId && <InboxEmpty message={inbox.emptyMessage} />}
        {inbox.status === 'ready' && inbox.selectedId && (
          <div className="grid items-start gap-6 min-[1350px]:grid-cols-[minmax(0,1fr)_clamp(23rem,30vw,30rem)]">
            <InboxTable rows={inbox.rows} selectedId={inbox.selectedId} onSelect={inbox.selectInvoice} batch={batch} />
            <div id="invoice-verdict" className="min-w-0 border-t wrap-anywhere min-[1350px]:border-t-0 min-[1350px]:border-l">
              <InvoiceVerdict invoiceId={inbox.selectedId} fileName={selected?.fileName} currentStatus={selected?.status} />
            </div>
          </div>
        )}
      </div>
    </AppShell>
  )
}
