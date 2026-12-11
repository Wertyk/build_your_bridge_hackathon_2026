import { Circle, CircleAlert, CircleCheck, CircleMinus, CircleX, Clock } from 'lucide-react'

import { TransactionLink } from '@/components/transaction-link'
import { formatUtcDateTime } from '@/lib/time'
import type { TimelineStage } from '../model'
import { XdrChecklist } from './XdrChecklist'

const markers = {
  pending: { Icon: Circle, color: 'text-muted-foreground' },
  unreported: { Icon: CircleMinus, color: 'text-muted-foreground' },
  done: { Icon: CircleCheck, color: 'text-foreground' },
  failed: { Icon: CircleX, color: 'text-danger' },
  warning: { Icon: CircleAlert, color: 'text-warning' },
}

function StageRow({ stage }: { stage: TimelineStage }) {
  const { label, current, state, pendingText, at, time, orderId, transaction, sameTransaction, terminal, notice, requotes, checks } = stage
  const pending = state === 'pending'
  const { Icon, color } = markers[state]

  return (
    <li aria-current={current ? 'step' : undefined} className="group/stage grid grid-cols-[2.25rem_minmax(0,1fr)]">
      <div aria-hidden className="relative flex justify-center pt-2.5">
        <span className="absolute top-0 bottom-0 w-px bg-border group-first/stage:top-4 group-last/stage:bottom-auto group-last/stage:h-4 group-only/stage:hidden" />
        <Icon className={`relative size-4 rounded-full bg-background ${color}`} />
      </div>
      <div className={`min-w-0 rounded-md px-2 py-2.5 sm:px-3 ${current ? 'bg-muted' : ''}`}>
        <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
          <h3 className={`text-sm leading-4 ${pending ? 'text-muted-foreground' : 'font-medium'}`}>{label}</h3>
          <div className="ml-auto flex flex-wrap items-baseline justify-end gap-x-4 gap-y-1">
            {at && at !== notice?.at && <time dateTime={at} className="text-xs whitespace-nowrap text-muted-foreground tabular-nums">{time}</time>}
            {pendingText && <span className="sr-only">{pendingText}</span>}
            {state === 'warning' && <span className="text-xs text-warning">Waiting for an operator decision</span>}
            {state === 'unreported' && <span className="text-xs text-muted-foreground">Not reported</span>}
            {state === 'done' && <span className="w-9 text-xs text-foreground">Done</span>}
          </div>
        </div>
        {notice && (
          <p className="mt-1 flex items-start gap-2 text-xs leading-4 text-muted-foreground">
            <Clock aria-hidden className="size-4 shrink-0 text-warning" />
            <span className="min-w-0 wrap-anywhere">
              {notice.message}
              <time dateTime={notice.at} className="block tabular-nums">{notice.time}</time>
            </span>
          </p>
        )}
        {terminal && (
          <div className="mt-1 text-sm text-danger">
            <p className="font-medium">{terminal.label}</p>
            <time dateTime={terminal.at} className="text-xs">{formatUtcDateTime(terminal.at, true)}</time>
            {terminal.message && <p className="wrap-anywhere">{terminal.message}</p>}
          </div>
        )}
        {requotes && requotes.length > 0 && (
          <div className="mt-2 space-y-2 border-l pl-3">
            {requotes.map(({ label, at }) => (
              <p key={at} className="flex items-start gap-2 text-xs">
                <CircleCheck aria-hidden className="size-4 shrink-0 text-foreground" />
                <span>{label} <time className="block text-muted-foreground" dateTime={at}>{formatUtcDateTime(at, true)}</time></span>
              </p>
            ))}
          </div>
        )}
        {(transaction || orderId || sameTransaction) && (
          <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs">
            {sameTransaction && <span className="text-muted-foreground">Same transaction</span>}
            {transaction && <TransactionLink {...transaction} />}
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
    <section className="min-w-0">
      <h2 id="payout-stages" className="mb-2 font-heading text-lg font-semibold">Payout stages</h2>
      <ol aria-labelledby="payout-stages">
        {stages.map((stage) => <StageRow key={stage.id} stage={stage} />)}
      </ol>
    </section>
  )
}
