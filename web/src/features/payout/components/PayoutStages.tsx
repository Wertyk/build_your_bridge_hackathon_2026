import { ArrowUpRight, Circle, CircleAlert, CircleCheck, CircleDot, CircleX } from 'lucide-react'

import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip'
import type { TimelineStage } from '../model'
import { XdrChecklist } from './XdrChecklist'

const markers = {
  pending: { Icon: Circle, color: 'text-muted-foreground' },
  reached: { Icon: CircleCheck, color: 'text-foreground' },
  confirmed: { Icon: CircleCheck, color: 'text-success' },
  success: { Icon: CircleCheck, color: 'text-success' },
  failed: { Icon: CircleX, color: 'text-danger' },
  warning: { Icon: CircleAlert, color: 'text-warning' },
}

function TransactionLink({ transaction }: { transaction: NonNullable<TimelineStage['transaction']> }) {
  const { href, hash, shortHash } = transaction
  return (
    <Tooltip>
      <TooltipTrigger render={
        <a
          href={href}
          target="_blank"
          rel="noreferrer"
          aria-label={`View transaction ${shortHash} on Stellar Expert (opens in a new tab)`}
          className="inline-flex items-center gap-1 rounded-sm font-mono text-info underline decoration-info/50 underline-offset-2 hover:decoration-info focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
        />
      }>
        {shortHash}
        <ArrowUpRight aria-hidden className="size-3" />
      </TooltipTrigger>
      <TooltipContent className="font-mono wrap-anywhere motion-reduce:animate-none">{hash}</TooltipContent>
    </Tooltip>
  )
}

function StageRow({ stage }: { stage: TimelineStage }) {
  const { label, current, state, at, time, orderId, transaction, message, previousStage, checks } = stage
  const pending = state === 'pending'
  const { Icon, color } = current && state === 'reached'
    ? { Icon: CircleDot, color: 'text-info' }
    : markers[state]

  return (
    <li aria-current={current ? 'step' : undefined} className="group/stage grid grid-cols-[2.25rem_minmax(0,1fr)]">
      <div aria-hidden className="relative flex justify-center pt-2.5">
        <span className="absolute top-0 bottom-0 w-px bg-border group-first/stage:top-4 group-last/stage:bottom-auto group-last/stage:h-4 group-only/stage:hidden" />
        <Icon className={`relative size-4 rounded-full bg-background ${color}`} />
      </div>
      <div className={`min-w-0 rounded-md px-2 py-2.5 sm:px-3 ${current ? 'bg-muted' : ''}`}>
        <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
          <h3 className={`text-sm leading-4 ${pending ? 'text-muted-foreground' : 'font-medium'}`}>{label}</h3>
          {at && <time dateTime={at} className="text-xs whitespace-nowrap text-muted-foreground tabular-nums">{time}</time>}
          {pending && <span className="sr-only">Upcoming</span>}
        </div>
        {previousStage && <p className="mt-1 text-xs text-muted-foreground">After {previousStage}</p>}
        {message && <p className={`mt-1 text-sm wrap-anywhere ${color}`}>{message}</p>}
        {(transaction || orderId) && (
          <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs">
            {transaction && <TransactionLink transaction={transaction} />}
            {orderId && <span className="min-w-0 text-muted-foreground">Order <code className="wrap-anywhere">{orderId}</code></span>}
          </div>
        )}
        {checks && checks.length > 0 && <XdrChecklist checks={checks} />}
      </div>
    </li>
  )
}

export function PayoutStages({ stages }: { stages: readonly TimelineStage[] }) {
  return (
    <section className="mt-6">
      <h2 id="payout-stages" className="mb-2 font-heading text-lg font-semibold">Payout stages</h2>
      <TooltipProvider delay={350}>
        <ol aria-labelledby="payout-stages">
          {stages.map((stage) => <StageRow key={stage.id} stage={stage} />)}
        </ol>
      </TooltipProvider>
    </section>
  )
}
