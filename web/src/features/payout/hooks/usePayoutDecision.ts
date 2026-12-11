import { useEffect, useRef, useState } from 'react'

import { ApiResponseError } from '@/data/api'
import type { PayoutEvent } from '@/data/types'
import { useApi } from '@/data/useApi'
import { useAppMode } from '@/features/demo/hooks/useAppMode'
import { useOperator } from '@/features/operator/hooks/useOperator'
import { formatMoney } from '@/lib/money'
import { decisionView } from '../model'

type Action = 'reapprove' | 'cancel'
type Submission = { holdKey: string; action: Action } & (
  | { status: 'pending' }
  | { status: 'error'; message: string }
  | { status: 'done'; message: string; waitingForQuorum: boolean }
)

function decisionError(error: unknown) {
  if (!(error instanceof ApiResponseError)) return 'Could not record the decision. Try again.'
  if (error.status === 409) return 'This payout is no longer waiting for a decision. The timeline shows its current step.'
  if (error.status === 503) return 'Payout services are not configured on this server.'
  return error.message
}

export function usePayoutDecision(payoutId: string, events: readonly PayoutEvent[], onDecided: () => void) {
  const api = useApi()
  const mode = useAppMode()
  const operator = useOperator()
  const view = decisionView(events, mode.status === 'ready' ? mode.meta.mode : undefined, operator.signedIn)
  const holdKey = view.visible ? view.holdKey : null
  const [stored, setSubmission] = useState<Submission>()
  const [lastCeiling, setLastCeiling] = useState<{ holdKey: string; value: string }>()
  const [confirmationKey, setConfirmationKey] = useState<string | null>(null)
  const inFlight = useRef(false)
  const activeHold = useRef(holdKey)

  useEffect(() => {
    activeHold.current = holdKey
    return () => { activeHold.current = null }
  }, [holdKey, payoutId])

  const submission = holdKey === null || stored?.holdKey === holdKey ? stored : undefined
  const pendingAction = stored?.status === 'pending' ? stored.action : null
  const blocked = !view.visible || Boolean(view.disabledReason) || pendingAction !== null
    || (submission?.status === 'done' && !submission.waitingForQuorum)
  const completed = stored?.status === 'done' && (!stored.waitingForQuorum || stored.holdKey === holdKey)
    ? stored
    : undefined
  const ceilingIsCurrent = lastCeiling?.holdKey === holdKey || (holdKey === null && completed?.action === 'reapprove')

  function decide(action: Action) {
    if (!holdKey || blocked || inFlight.current) return
    operator.run(async () => {
      if (inFlight.current || activeHold.current !== holdKey) return
      inFlight.current = true
      setSubmission({ holdKey, action, status: 'pending' })
      try {
        const result = await (action === 'reapprove' ? api.reapprovePayout(payoutId) : api.cancelPayout(payoutId))
        if (activeHold.current !== holdKey) return

        const waitingForQuorum = result.state === 'needs_reapproval'
        const message = action === 'cancel'
          ? 'Cancellation recorded.'
          : waitingForQuorum
            ? 'One approval recorded. Waiting for another operator.'
            : 'Approved. The payout continues with a new quote.'
        if (action === 'reapprove') {
          setLastCeiling({ holdKey, value: formatMoney(result.ceilingUsdc, 'USDC', { exact: true }) })
        }
        setSubmission({ holdKey, action, status: 'done', waitingForQuorum, message })
        onDecided()
      } catch (error) {
        if (activeHold.current !== holdKey) return
        if (error instanceof ApiResponseError && error.status === 401) {
          setSubmission(undefined)
          throw error
        }
        setSubmission({ holdKey, action, status: 'error', message: decisionError(error) })
        if (error instanceof ApiResponseError && error.status === 409) onDecided()
      } finally {
        inFlight.current = false
        if (activeHold.current !== holdKey) {
          setSubmission((current) => current?.holdKey === holdKey && current.status === 'pending' ? undefined : current)
        }
      }
    })
  }

  return {
    view,
    blocked,
    pendingAction,
    feedback: submission?.status === 'error' ? submission : completed,
    ceiling: lastCeiling && completed?.action !== 'cancel' ? {
      label: ceilingIsCurrent ? 'Current USDC ceiling' : 'Last reported USDC ceiling',
      value: lastCeiling.value,
    } : undefined,
    confirmationOpen: view.visible && !blocked && confirmationKey === holdKey,
    onConfirmationChange: (open: boolean) => setConfirmationKey(open ? holdKey : null),
    approve: () => decide('reapprove'),
    cancel() {
      setConfirmationKey(null)
      decide('cancel')
    },
  }
}
