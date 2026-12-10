import { cn } from 'cn'
import { ArrowRight, CircleAlert, Clock, List, RotateCw } from 'lucide-react'

import { AppShell } from '@/components/app-shell/AppShell'
import { Button, buttonVariants } from '@/components/ui/button'
import { PayoutStages } from '@/features/payout/components/PayoutStages'
import { PayoutStatuses } from '@/features/payout/components/PayoutStatuses'
import { usePayoutTimeline } from '@/features/payout/hooks/usePayoutTimeline'

export function PayoutPage({ payoutId }: { payoutId: string }) {
  const { stages, statuses, connection, recorded, hasPassport, canReconnect, reconnect } = usePayoutTimeline(payoutId)

  return (
    <AppShell current="batches">
      <div className="w-full max-w-3xl px-4 pt-6 pb-8 md:px-6 md:pt-8">
        <header className="mb-4 flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
          <div>
            <h1 className="text-2xl leading-[1.15] font-bold tracking-[-0.02em] [font-stretch:var(--headline-stretch)]">
              Payout timeline
            </h1>
            {recorded && <p className="mt-2 text-xs text-muted-foreground">Recorded payout · read-only</p>}
          </div>
          {hasPassport && (
            <a
              href={`/app/passports/${encodeURIComponent(payoutId)}`}
              className={cn(buttonVariants(), 'rounded-md focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2')}
            >
              Open payment passport
              <ArrowRight aria-hidden />
            </a>
          )}
        </header>

        {statuses && <PayoutStatuses statuses={statuses} />}

        {connection === 'loading' && (
          <p role="status" className="mt-4 flex items-center gap-2 text-sm text-muted-foreground">
            <Clock aria-hidden className="size-4 shrink-0" />
            Waiting for payout events
          </p>
        )}
        {connection === 'empty' && (
          <p role="status" className="mt-4 flex items-center gap-2 text-sm text-muted-foreground">
            <List aria-hidden className="size-4 shrink-0" />
            No payout events were recorded for this payout.
          </p>
        )}
        {connection === 'retrying' && (
          <p role="status" className="mt-4 flex items-center gap-2 text-sm text-warning">
            <RotateCw aria-hidden className="size-4 shrink-0" />
            Connection to payout updates lost. Reconnecting.
          </p>
        )}
        {connection === 'error' && (
          <p role="alert" className="mt-4 flex items-center gap-2 text-sm text-danger">
            <CircleAlert aria-hidden className="size-4 shrink-0" />
            Could not connect to payout updates.
          </p>
        )}
        {canReconnect && (
          <Button type="button" variant="outline" onClick={reconnect} className="mt-3 rounded-md border-input">
            <RotateCw aria-hidden />
            Reconnect
          </Button>
        )}

        {connection !== 'empty' && <PayoutStages stages={stages} />}
      </div>
    </AppShell>
  )
}
