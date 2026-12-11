import { CircleAlert, CircleCheck, CircleDot, CircleX, Clock } from 'lucide-react'

import type { BatchRowRecord } from '../batch-rows'

const link = 'inline-flex min-h-11 items-center rounded-sm text-info underline underline-offset-4 focus-visible:ring-2 focus-visible:ring-ring md:min-h-7'
const labels = {
  open: { label: 'To review', Icon: Clock, tone: 'text-muted-foreground' },
  in_batch: { label: 'Queued', Icon: Clock, tone: 'text-muted-foreground' },
  paying: { label: 'In payout', Icon: CircleDot, tone: 'text-info' },
  paid: { label: 'Paid', Icon: CircleCheck, tone: 'text-success' },
  needs_decision: { label: 'Needs a decision', Icon: CircleAlert, tone: 'text-warning' },
  blocked: { label: 'Blocked', Icon: CircleX, tone: 'text-danger' },
  failed: { label: 'Failed', Icon: CircleX, tone: 'text-danger' },
  cancelled: { label: 'Cancelled', Icon: CircleX, tone: 'text-danger' },
}

export function BatchRowRecords({ record, invoice }: { record: BatchRowRecord; invoice: string }) {
  const { label, Icon, tone } = labels[record.status]
  return (
    <div className="flex flex-wrap items-center gap-x-3 text-xs">
      <span className={`inline-flex items-center gap-1 font-medium ${tone}`}>
        <Icon aria-hidden className="size-3.5 shrink-0" />{label}
      </span>
      <a href={record.payout} aria-label={`Open payout for ${invoice}`} className={link}>Open payout</a>
      {record.passport && <a href={record.passport} aria-label={`Open passport for ${invoice}`} className={link}>Open passport</a>}
    </div>
  )
}
