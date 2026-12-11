import { Clock } from 'lucide-react'

import { Progress } from '@/components/ui/progress'

import type { useQuoteCountdown } from '../hooks/useQuoteCountdown'

export function QuoteCountdown({ countdown, expiredText }: {
  countdown: ReturnType<typeof useQuoteCountdown>
  expiredText: string
}) {
  if (!countdown || countdown.expired) {
    return (
      <p className="flex items-start gap-2 text-xs text-muted-foreground">
        <Clock aria-hidden className="size-4 shrink-0" />
        {countdown ? expiredText : 'Quote expiry is unavailable.'}
      </p>
    )
  }
  const remaining = `${countdown.label} remaining`
  return (
    <>
      <Progress
        value={countdown.value}
        max={countdown.max}
        aria-label="Quote time remaining"
        aria-valuetext={remaining}
        aria-description={remaining}
        className="gap-1.5 [&_[data-slot=progress-indicator]]:bg-foreground [&_[data-slot=progress-indicator]]:motion-reduce:transition-none [&_[data-slot=progress-track]]:rounded-sm [&_[data-slot=progress-track]]:bg-border"
      >
        <span className="flex w-full items-center gap-2 text-xs text-muted-foreground">
          <Clock aria-hidden className="size-4" />
          Time remaining
          <span className="ml-auto font-medium text-foreground tabular-nums">{countdown.label}</span>
        </span>
      </Progress>
      <span role="status" className="sr-only">{countdown.notice}</span>
    </>
  )
}
