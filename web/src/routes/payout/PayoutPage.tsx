import { cn } from 'cn'
import { ArrowRight, CircleAlert, CircleX, Clock, List, RotateCw } from 'lucide-react'

import { PaidConfirmation } from '@/components/paid-confirmation'
import { PayoutBreadcrumb } from '@/components/payout-breadcrumb'
import { AppShell } from '@/components/app-shell/AppShell'
import { Card } from '@/components/ui/card'
import { Details } from '@/components/ui/details'
import { Button, buttonVariants } from '@/components/ui/button'
import { OperatorControls } from '@/features/operator/OperatorControls'
import { PayoutDecision, PayoutDecisionNotice } from '@/features/payout/components/PayoutDecision'
import { PayoutStages } from '@/features/payout/components/PayoutStages'
import { PayoutStatuses } from '@/features/payout/components/PayoutStatuses'
import { usePayoutDecision } from '@/features/payout/hooks/usePayoutDecision'
import { presentTimeline, type SettlementStatuses } from '@/features/payout/model'
import { usePayoutSummary } from '@/features/payout/hooks/usePayoutSummary'
import { passportUrl } from '@/lib/records'
import { usePageTitle } from '@/lib/usePageTitle'
import { usePayoutTimeline, type PayoutConnection } from '@/features/payout/hooks/usePayoutTimeline'

const streamMessages = {
  loading: { Icon: Clock, text: 'Waiting for the first status' },
  empty: { Icon: List, text: 'No payout events were recorded for this payout.' },
  retrying: { Icon: RotateCw, text: 'Status unavailable. Retrying…' },
  error: { Icon: CircleAlert, text: 'Could not connect to payout updates.' },
}

function SettlementStatusCard({ statuses, connection }: { statuses?: SettlementStatuses; connection: PayoutConnection }) {
  const unavailable = connection === 'retrying' || connection === 'error'
  if (statuses && !unavailable) return <PayoutStatuses statuses={statuses} />

  const { Icon, text } = connection === 'receiving' || connection === 'ended'
    ? streamMessages.loading
    : streamMessages[connection]
  return (
    <section aria-label="Settlement statuses">
      <Card className="gap-0 rounded-md border p-4 ring-0">
        <p role={connection === 'error' ? 'alert' : 'status'} className="flex items-center gap-2 text-sm text-muted-foreground">
          <Icon aria-hidden className="size-4 shrink-0" />
          {text}
        </p>
      </Card>
    </section>
  )
}

export function PayoutPage({ payoutId }: { payoutId: string }) {
  const { events, connection, recorded, live, network, recordedSigners, canReconnect, resubscribe } = usePayoutTimeline(payoutId)
  const details = usePayoutSummary(payoutId, events, live)
  const decision = usePayoutDecision(payoutId, events, details, resubscribe)
  const { identity, fiat, paidUsdc, ceiling, exactCeiling, paidTime, paid } = details
  const { stages, statuses, outcome, stageNumber, stageCount } = presentTimeline(
    events, { ...recordedSigners, ...decision.resolvedNames }, network, paid,
  )
  usePageTitle(identity ? `Payout · ${identity.invoiceNumber}` : 'Payout timeline')

  return (
    <AppShell current="batches">
      <div className="w-full max-w-3xl px-4 pt-6 pb-8 md:px-6 md:pt-8 xl:max-w-none">
        <div className="mb-3"><PayoutBreadcrumb invoice={identity?.invoiceNumber} /></div>
        <header className="mb-4 flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
          <div className="min-w-0">
            <h1 className="text-2xl leading-[1.15] font-bold tracking-[-0.02em] [font-stretch:var(--headline-stretch)]">
              Payout timeline
            </h1>
            {identity && <p className="mt-2 text-sm wrap-anywhere text-muted-foreground">{identity.invoiceNumber} · {identity.supplier} · {fiat}{paidUsdc && ` · paid ${paidUsdc}`}{ceiling && ` · ceiling ${ceiling}`}</p>}
            {recorded && !paid && <p role="status" className="mt-2 text-xs text-muted-foreground">Replaying recorded run · stage {stageNumber} of {stageCount}</p>}
            {exactCeiling && (
              <Details className="mt-1"><p className="text-xs text-muted-foreground">Approved ceiling {exactCeiling}</p></Details>
            )}
          </div>
          <OperatorControls hideSwitch={Boolean(!paid && decision.switchOperator)} />
        </header>

        {paid && (
          <div className="mb-5 space-y-3">
            {identity && fiat && <PaidConfirmation fiat={fiat} holder={details.summary?.holderName} time={paidTime} timeSource={live ? 'live' : recorded ? 'replay' : undefined} />}
            <a href={passportUrl(payoutId)} className={cn(buttonVariants(), 'min-h-11 rounded-md md:min-h-8 focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2')}>
              Open payment passport
              <ArrowRight aria-hidden />
            </a>
          </div>
        )}
        <div className="grid items-start gap-6 xl:grid-cols-[minmax(0,7fr)_minmax(0,5fr)]">
          <div className="min-w-0 xl:sticky xl:top-6 xl:col-start-2 xl:row-start-1">
            <SettlementStatusCard statuses={statuses} connection={connection} />
            {outcome && (
              <p role="status" className="mt-4 flex items-center gap-2 text-sm font-medium text-danger">
                <CircleX aria-hidden className="size-4 shrink-0" />
                {outcome.label}
              </p>
            )}

            {canReconnect && (
              <Button type="button" variant="outline" onClick={resubscribe} className="mt-3 rounded-md border-input">
                <RotateCw aria-hidden />
                Reconnect
              </Button>
            )}

            {!paid && (decision.view.visible ? <PayoutDecision decision={decision} /> : (decision.feedback || decision.ceiling) && (
              <div className="mt-4"><PayoutDecisionNotice feedback={decision.feedback} ceiling={decision.ceiling} /></div>
            ))}
          </div>
          <div className="min-w-0 xl:col-start-1 xl:row-start-1">
            <PayoutStages stages={stages} />
          </div>
        </div>
      </div>
    </AppShell>
  )
}
