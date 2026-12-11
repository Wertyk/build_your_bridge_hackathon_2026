import { CircleAlert, Clock, FileText } from 'lucide-react'
import { useEffect, useState } from 'react'

import { AppShell } from '@/components/app-shell/AppShell'
import { Alert, AlertTitle } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { BatchPayoutAction } from '@/features/approve/BatchPayoutAction'
import { ExistingBatchApproval } from '@/features/approve/ExistingBatchApproval'
import { canStartBatchPayout } from '@/features/approve/hooks/useApproveBatch'
import { BatchTable } from '@/features/batches/components/BatchTable'
import { batchUrl } from '@/lib/records'
import { usePageTitle } from '@/lib/usePageTitle'
import { useBatches } from '@/features/batches/hooks/useBatches'
import { useAppMode } from '@/features/demo/hooks/useAppMode'
import { OperatorControls } from '@/features/operator/OperatorControls'

export function BatchesPage() {
  const [revision, setRevision] = useState(0)
  return <BatchesView key={revision} refresh={() => setRevision((value) => value + 1)} />
}

function BatchesView({ refresh }: { refresh: () => void }) {
  const batches = useBatches()
  const mode = useAppMode()
  const title = 'Batches'
  usePageTitle(title)
  useEffect(() => {
    if (batches.status !== 'ready' || !window.location.hash.startsWith('#batch-')) return
    const row = batches.rows.find(({ batch }) => batchUrl(batch.id) === window.location.pathname + window.location.hash)
    if (row) document.getElementById(`batch-${row.batch.id}`)?.scrollIntoView?.({ block: 'center' })
  }, [batches])
  const canReview = mode.status === 'ready'
  const replay = mode.status === 'ready' && mode.meta.mode === 'replay'

  return (
    <AppShell current="batches">
      <div className="px-4 pt-6 pb-8 md:px-6 md:pt-8">
        <header className="mb-4 flex flex-wrap items-center justify-between gap-x-6 gap-y-3">
          <h1 className="text-2xl leading-[1.15] font-bold tracking-[-0.02em] [font-stretch:var(--headline-stretch)]">{title}</h1>
          <OperatorControls />
        </header>
        {batches.status === 'loading' && (
          <div role="status" className="space-y-3 border-y py-4 text-sm text-muted-foreground">
            <p className="flex items-center gap-2"><Clock aria-hidden className="size-4" />Loading {title.toLowerCase()}…</p>
            <Skeleton aria-hidden className="h-10 w-full motion-reduce:animate-none" />
          </div>
        )}
        {batches.status === 'empty' && (
          <p role="status" className="flex items-center gap-2 border-y py-4 text-sm text-muted-foreground">
            <FileText aria-hidden className="size-4 shrink-0" />
            No batches yet.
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
            renderReview={canReview ? ({ batch, approvalInvoices }) => {
              return (
                <div className="flex flex-wrap items-start gap-2 xl:flex-col">
                  <ExistingBatchApproval
                    batch={batch}
                    invoices={approvalInvoices}
                    onBatchChanged={refresh}
                    initiallyOpen={replay && batchUrl(batch.id) === window.location.pathname + window.location.hash}
                  />
                  {!replay && canStartBatchPayout(batch) && (
                    <BatchPayoutAction batchId={batch.id} multiple={batch.invoiceIds.length > 1} refresh={refresh} />
                  )}
                </div>
              )
            } : undefined}
          />
        )}
      </div>
    </AppShell>
  )
}
