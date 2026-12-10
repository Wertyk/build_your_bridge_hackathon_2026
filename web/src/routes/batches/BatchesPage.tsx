import { CircleAlert, Clock, FileText } from 'lucide-react'

import { AppShell } from '@/components/app-shell/AppShell'
import { Alert, AlertTitle } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { RecordedBatchApproval } from '@/features/approve/RecordedBatchApproval'
import { BatchTable } from '@/features/batches/components/BatchTable'
import { useBatches } from '@/features/batches/hooks/useBatches'
import { useAppMode } from '@/features/demo/hooks/useAppMode'

export function BatchesPage({ paidOnly = false }: { paidOnly?: boolean }) {
  const batches = useBatches(paidOnly)
  const mode = useAppMode()
  const title = paidOnly ? 'Passports' : 'Batches'
  const canReview = !paidOnly && mode.status === 'ready' && mode.meta.mode === 'replay'

  return (
    <AppShell current={paidOnly ? 'passports' : 'batches'}>
      <div className="px-4 pt-6 pb-8 md:px-6 md:pt-8">
        <h1 className="mb-4 text-2xl leading-[1.15] font-bold tracking-[-0.02em] [font-stretch:var(--headline-stretch)]">{title}</h1>
        {batches.status === 'loading' && (
          <div role="status" className="space-y-3 border-y py-4 text-sm text-muted-foreground">
            <p className="flex items-center gap-2"><Clock aria-hidden className="size-4" />Loading {title.toLowerCase()}…</p>
            <Skeleton aria-hidden className="h-10 w-full motion-reduce:animate-none" />
          </div>
        )}
        {batches.status === 'empty' && (
          <p role="status" className="flex items-center gap-2 border-y py-4 text-sm text-muted-foreground">
            <FileText aria-hidden className="size-4 shrink-0" />
            {paidOnly ? 'No payment passports yet.' : 'No batches yet.'}
          </p>
        )}
        {batches.status === 'error' && (
          <Alert variant="destructive" className="rounded-md">
            <CircleAlert aria-hidden />
            <AlertTitle>Could not load {title.toLowerCase()}.</AlertTitle>
            <div className="col-start-2 mt-2">
              <Button type="button" variant="outline" className="rounded-md border-input text-foreground" onClick={batches.retry}>Try again</Button>
            </div>
          </Alert>
        )}
        {batches.status === 'ready' && (
          <BatchTable
            label={title}
            rows={batches.rows}
            renderReview={canReview ? (row) => <RecordedBatchApproval batch={row.batch} invoices={row.approvalInvoices} /> : undefined}
          />
        )}
      </div>
    </AppShell>
  )
}
