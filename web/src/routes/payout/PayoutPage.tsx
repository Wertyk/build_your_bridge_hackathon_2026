import { cn } from 'cn'
import { ArrowRight, CircleAlert, CircleX, Clock, List, RotateCw } from 'lucide-react'

import { PaidConfirmation } from '@/components/paid-confirmation'
import { PayoutBreadcrumb } from '@/components/payout-breadcrumb'
import { AppShell } from '@/components/app-shell/AppShell'
import { Button, buttonVariants } from '@/components/ui/button'
import { OperatorControls } from '@/features/operator/OperatorControls'
import { PayoutDecision, PayoutDecisionNotice } from '@/features/payout/components/PayoutDecision'
import { PayoutStages } from '@/features/payout/components/PayoutStages'
import { PayoutStatuses } from '@/features/payout/components/PayoutStatuses'
import { usePayoutDecision } from '@/features/payout/hooks/usePayoutDecision'
import { presentTimeline } from '@/features/payout/model'
import { usePayoutSummary } from '@/features/payout/hooks/usePayoutSummary'
import { passportUrl } from '@/lib/records'
import { usePageTitle } from '@/lib/usePageTitle'
import { usePayoutTimeline } from '@/features/payout/hooks/usePayoutTimeline'

export function PayoutPage({ payoutId }: { payoutId: string }) {
  const { events, connection, recorded, network, recordedSigners, canReconnect, resubscribe } = usePayoutTimeline(payoutId)
  const details = usePayoutSummary(payoutId, events)
  const decision = usePayoutDecision(payoutId, events, details, resubscribe)
  const { stages, statuses, outcome } = presentTimeline(events, { ...recordedSigners, ...decision.resolvedNames }, network)
  const { identity, fiat, usdc, paidTime, paid } = details
  usePageTitle(identity ? `Payout · ${identity.invoiceNumber}` : 'Payout timeline')

  return (
    <AppShell current="batches">
      <div className="w-full max-w-3xl px-4 pt-6 pb-8 md:px-6 md:pt-8">
        <PayoutBreadcrumb invoice={identity?.invoiceNumber} />
        <header className="mb-4 flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
          <div>
            <h1 className="text-2xl leading-[1.15] font-bold tracking-[-0.02em] [font-stretch:var(--headline-stretch)]">
              Payout timeline
            </h1>
            {identity && <p className="mt-2 text-sm text-muted-foreground">{identity.invoiceNumber} · {identity.supplier} · {fiat} · {usdc}</p>}
            {recorded && <p className="mt-2 text-xs text-muted-foreground">Recorded payout · read-only</p>}
          </div>
          <OperatorControls primarySwitch={Boolean(decision.approvedByYou)} />
        </header>

        {paid && (
          <div className="mb-5 space-y-3">
            {identity && fiat && <PaidConfirmation fiat={fiat} supplier={identity.supplier} time={paidTime} />}
            <a href={passportUrl(payoutId)} className={cn(buttonVariants({ variant: 'outline' }), 'rounded-md border-input focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2')}>
              Open payment passport
              <ArrowRight aria-hidden />
            </a>
          </div>
        )}
        {(!paid || events.length > 0) && <PayoutStatuses statuses={statuses} />}
        {outcome && (
          <p role="status" className="mt-4 flex items-center gap-2 text-sm font-medium text-danger">
            <CircleX aria-hidden className="size-4 shrink-0" />
            {outcome.label}
          </p>
        )}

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
          <Button type="button" variant="outline" onClick={resubscribe} className="mt-3 rounded-md border-input">
            <RotateCw aria-hidden />
            Reconnect
          </Button>
        )}

        {decision.view.visible ? <PayoutDecision decision={decision} /> : (decision.feedback || decision.ceiling) && (
          <div className="mt-4"><PayoutDecisionNotice feedback={decision.feedback} ceiling={decision.ceiling} /></div>
        )}
        <PayoutStages stages={stages} />
      </div>
    </AppShell>
  )
}
