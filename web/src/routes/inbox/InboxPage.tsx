import { AppShell } from '@/components/app-shell/AppShell'
import { InboxEmpty, InboxError } from '@/features/inbox/components/InboxStatus'
import { InboxTable, InboxTableSkeleton } from '@/features/inbox/components/InboxTable'
import { useInbox, useInboxBatch } from '@/features/inbox/hooks/useInbox'
import { InvoiceVerdict } from '@/features/verdict/InvoiceVerdict'

export function InboxPage() {
  const inbox = useInbox()
  const batch = useInboxBatch(inbox.status === 'ready' ? inbox.rows : [])
  const approving = inbox.status === 'ready' && batch.approval.open

  return (
    <AppShell current={approving ? 'batches' : 'inbox'}>
      <div className="px-4 pt-6 pb-8 md:px-6 md:pt-8">
        <h1 className="mb-4 text-2xl leading-[1.15] font-bold tracking-[-0.02em] [font-stretch:var(--headline-stretch)]">
          Inbox
        </h1>
        {inbox.status === 'loading' && <InboxTableSkeleton />}
        {inbox.status === 'empty' && <InboxEmpty />}
        {inbox.status === 'error' && <InboxError onRetry={inbox.retry} />}
        {inbox.status === 'ready' && (
          <div className="grid items-start gap-6 xl:grid-cols-[minmax(0,1fr)_clamp(23rem,33.333vw,30rem)]">
            <InboxTable rows={inbox.rows} selectedId={inbox.selectedId} onSelect={inbox.selectInvoice} batch={batch} />
            <div id="invoice-verdict" className="min-w-0 border-t wrap-anywhere xl:border-t-0 xl:border-l">
              <InvoiceVerdict invoiceId={inbox.selectedId} />
            </div>
          </div>
        )}
      </div>
    </AppShell>
  )
}
