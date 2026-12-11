import { useCallback, useEffect, useState } from 'react'

import type { Approval, PayoutEvent } from '@/data/types'
import { useApi } from '@/data/useApi'
import { useAppMode } from '@/features/demo/hooks/useAppMode'
import { payoutEventKey, recordedRequoteSigners, requoteApprovalCount } from '../model'

export type PayoutConnection = 'loading' | 'receiving' | 'retrying' | 'ended' | 'empty' | 'error'

export function usePayoutTimeline(payoutId: string) {
  const api = useApi()
  const mode = useAppMode()
  const recorded = mode.status === 'ready' && mode.meta.mode === 'replay'
  const [events, setEvents] = useState<PayoutEvent[]>([])
  const [passportApprovals, setPassportApprovals] = useState<Approval[]>([])
  const canReadRecordedVotes = events.some(requoteApprovalCount) && events.some(({ gaianStatus }) => gaianStatus === 'completed')
  useEffect(() => {
    if (!canReadRecordedVotes) return
    let active = true
    api.getPassport(payoutId).then(({ approvals }) => {
      if (active) setPassportApprovals(approvals)
    }, () => {})
    return () => { active = false }
  }, [api, payoutId, canReadRecordedVotes])

  const [attempt, setAttempt] = useState(0)
  const [connection, setConnection] = useState<PayoutConnection>('loading')
  const resubscribe = useCallback(() => {
    setConnection('loading')
    setAttempt((previous) => previous + 1)
  }, [])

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

  return {
    events,
    recordedSigners: recordedRequoteSigners(events, passportApprovals),
    recorded,
    live: mode.status === 'ready' && mode.meta.mode === 'live',
    network: mode.status === 'ready' ? mode.meta.network : undefined,
    connection,
    canReconnect: connection === 'error' || connection === 'retrying',
    resubscribe,
  }
}
