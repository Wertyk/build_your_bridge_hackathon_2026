import { useEffect, useState } from 'react'

import { fixturesApi } from '@/data/fixtures'
import type { PayoutEvent } from '@/data/types'
import { useApi } from '@/data/useApi'
import { payoutEventKey, presentTimeline } from '../model'

export function usePayoutTimeline(payoutId: string) {
  const api = useApi()
  const recorded = api === fixturesApi
  const [events, setEvents] = useState<PayoutEvent[]>([])
  const [attempt, setAttempt] = useState(0)
  const [connection, setConnection] = useState<'loading' | 'receiving' | 'empty' | 'error'>('loading')

  useEffect(() => {
    let active = true
    let received = false
    let outcome: 'empty' | 'error' | undefined
    let unsubscribe: (() => void) | undefined
    try {
      unsubscribe = api.subscribePayout(payoutId, (event) => {
        if (!active || outcome === 'error' || event.payoutId !== payoutId) return

        received = true
        setConnection('receiving')
        setEvents((current) => {
          const key = payoutEventKey(event)
          return current.some((previous) => payoutEventKey(previous) === key) ? current : [...current, event]
        })
      })
      // The recorded adapter emits its entire replay synchronously.
      if (recorded && !received) outcome = 'empty'
    } catch {
      outcome = 'error'
    }
    if (outcome) {
      const state = outcome
      queueMicrotask(() => {
        if (active) setConnection(state)
      })
    }
    return () => {
      active = false
      unsubscribe?.()
    }
  }, [api, payoutId, attempt, recorded])

  const timeline = presentTimeline(events)
  return {
    ...timeline,
    recorded,
    connection,
    canReconnect: connection === 'error' || (!recorded && !timeline.stopped && !timeline.hasPassport),
    reconnect() {
      setConnection('loading')
      setAttempt((previous) => previous + 1)
    },
  }
}
