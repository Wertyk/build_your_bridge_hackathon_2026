import { Circle, CircleAlert, CircleCheck, CircleDot, CircleX } from 'lucide-react'

import { Card } from '@/components/ui/card'
import { Separator } from '@/components/ui/separator'
import type { SettlementStatuses, Status } from '../model'

const appearances = {
  neutral: { Icon: Circle, color: 'text-muted-foreground' },
  info: { Icon: CircleDot, color: 'text-info' },
  warning: { Icon: CircleAlert, color: 'text-warning' },
  success: { Icon: CircleCheck, color: 'text-success' },
  danger: { Icon: CircleX, color: 'text-danger' },
}

function StatusRow({ service, status }: { service: string; status: Status }) {
  const { Icon, color } = appearances[status.tone]
  return (
    <dl className="flex min-h-10 flex-wrap items-center justify-between gap-x-4 gap-y-1 px-4 py-2">
      <dt className="font-medium">{service}</dt>
      <dd className={`inline-flex items-center gap-2 font-medium ${color}`}>
        <Icon aria-hidden className="size-4 shrink-0" />
        {status.label}
      </dd>
    </dl>
  )
}

export function PayoutStatuses({ statuses }: { statuses: SettlementStatuses }) {
  return (
    <section aria-label="Settlement statuses">
      <Card className="gap-0 rounded-md border py-0 ring-0" aria-live="polite" aria-atomic="true">
        <StatusRow service="Stellar payment to Gaian" status={statuses.stellar} />
        <Separator />
        <StatusRow service="Gaian payout" status={statuses.gaian} />
      </Card>
    </section>
  )
}
