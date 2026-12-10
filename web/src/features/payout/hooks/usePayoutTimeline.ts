import { useEffect, useState } from 'react'

import { fixturesApi } from '@/data/fixtures'
import type { PayoutEvent } from '@/data/types'
import { useApi } from '@/data/useApi'
import { payoutEventKey, presentTimeline } from '../model'

export type PayoutConnection = 'loading' | 'receiving' | 'retrying' | 'ended' | 'empty' | 'error'

export function usePayoutTimeline(payoutId: string) {
  const api = useApi()
  // Label only; the replay mode from /api/meta replaces this check in TASK-34.
  const recorded = api === fixturesApi
  const [events, setEvents] = useState<PayoutEvent[]>([])
  const [attempt, setAttempt] = useState(0)
  const [connection, setConnection] = useState<PayoutConnection>('loading')

  useEffect(() => {
    let active = true
    let received = false
    let failed = false
    let unsubscribe: (() => void) | undefined
    // Adapters may signal while subscribing; the end and error states land after the effect.
    const settle = (state: PayoutConnection) => {
      queueMicrotask(() => {
        if (active) setConnection(state)
      })
    }
    try {
      unsubscribe = api.subscribePayout(
        payoutId,
        (event) => {
          if (!active || failed || event.payoutId !== payoutId) return

          received = true
          setConnection('receiving')
          setEvents((current) => {
            const key = payoutEventKey(event)
            return current.some((previous) => payoutEventKey(previous) === key) ? current : [...current, event]
          })
        },
        {
          onEnd: () => settle(received ? 'ended' : 'empty'),
          onError: ({ retrying }) => settle(retrying ? 'retrying' : 'error'),
        },
      )
    } catch {
      failed = true
      settle('error')
    }
    return () => {
      active = false
      unsubscribe?.()
    }
  }, [api, payoutId, attempt])

  const timeline = presentTimeline(events)
  const finished = connection === 'ended' || connection === 'empty'
  return {
    ...timeline,
    recorded,
    connection,
    canReconnect:
      connection === 'error' ||
      connection === 'retrying' ||
      (!finished && !timeline.stopped && !timeline.hasPassport),
    reconnect() {
      setConnection('loading')
      setAttempt((previous) => previous + 1)
    },
  }
}
