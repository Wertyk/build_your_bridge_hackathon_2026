import { InvoiceVerdict } from '@/features/verdict/InvoiceVerdict'

/** One invoice's verdict on its own page. The inbox (TASK-31) shows the same panel beside its table. */
export function InvoicePage({ invoiceId }: { invoiceId: string }) {
  return (
    <main className="min-h-svh bg-muted md:py-8">
      <div className="mx-auto max-w-[30rem] overflow-hidden border-y bg-background md:rounded-[var(--radius)] md:border">
        <InvoiceVerdict invoiceId={invoiceId} />
      </div>
    </main>
  )
}
