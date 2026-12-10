import { CircleAlert, CircleCheck, Clock } from 'lucide-react'

import { Button } from '@/components/ui/button'

import type { useStartPayout } from '../hooks/useStartPayout'

type Payout = ReturnType<typeof useStartPayout>

export function StartPayoutButton({ payout, inTable = false }: { payout: Payout; inTable?: boolean }) {
  return (
    <Button
      type="button"
      variant={inTable ? 'outline' : 'default'}
      className="rounded-md border-input focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2"
      disabled={payout.pending || payout.state.status === 'started'}
      onClick={payout.start}
    >
      {payout.pending ? 'Starting…' : 'Start payout'}
    </Button>
  )
}

export function StartPayoutStatus({ payout }: { payout: Payout }) {
  const { state } = payout
  if (state.status === 'idle') return null

  if (state.status === 'error') {
    return (
      <p role="alert" className="flex items-start gap-2 text-sm whitespace-normal wrap-anywhere text-danger">
        <CircleAlert aria-hidden className="mt-0.5 size-4 shrink-0" />
        {state.message}
      </p>
    )
  }

  const Icon = state.status === 'starting' ? Clock : CircleCheck
  return (
    <p role="status" className="flex items-start gap-2 text-xs whitespace-normal text-muted-foreground">
      <Icon aria-hidden className="size-4 shrink-0" />
      {state.status === 'starting' ? 'Starting payout…' : 'Payout started.'}
    </p>
  )
}
