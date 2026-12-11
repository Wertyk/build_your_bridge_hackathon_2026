import { useEffect, useRef, useState } from 'react'

import { ApiResponseError } from '@/data/api'
import type { PayoutEvent } from '@/data/types'
import { useApi } from '@/data/useApi'
import { useQuoteCountdown } from '@/features/approve/hooks/useQuoteCountdown'
import { useAppMode } from '@/features/demo/hooks/useAppMode'
import { useOperator } from '@/features/operator/hooks/useOperator'
import { alreadyApproved } from '@/lib/approvals'
import { formatMoney, formatUsdcCeiling, formatUsdcDifference } from '@/lib/money'
import { formatUtcTime } from '@/lib/time'
import { decisionView } from '../model'
import type { usePayoutSummary } from './usePayoutSummary'

type Action = 'reapprove' | 'cancel'
type Submission = { holdKey: string; action: Action } & (
  | { status: 'pending' }
  | { status: 'error'; message: string; staleQuoteFor?: string }
  | { status: 'done'; message: string | null; waitingForQuorum: boolean; ceiling?: string }
)

function decisionError(error: unknown) {
  if (!(error instanceof ApiResponseError)) return 'Could not record the decision. Try again.'
  if (error.status === 409) return 'The price changed while this page was open. Review the new quote.'
  if (error.status === 503) return 'Payout services are not configured on this server.'
  return error.message
}

export function usePayoutDecision(
  payoutId: string,
  events: readonly PayoutEvent[],
  details: ReturnType<typeof usePayoutSummary>,
  onDecided: () => void,
) {
  const api = useApi()
  const mode = useAppMode()
  const operator = useOperator()
  const view = decisionView(events, mode.status === 'ready' ? mode.meta.mode : undefined, operator.signedIn)
  const holdKey = view.visible ? view.holdKey : null
  const review = view.visible ? details.summary?.decision : null
  const decisionKey = review && JSON.stringify([payoutId, holdKey, review.round, review.quoteId])
  const countdown = useQuoteCountdown(operator.live && !review?.approvals.length ? review?.quoteExpiresAt : undefined)
  const [stored, setSubmission] = useState<Submission>()
  const [resolvedNames, setResolvedNames] = useState<Record<string, string[]>>({})
  const [confirmationKey, setConfirmationKey] = useState<string | null>(null)
  const inFlight = useRef(false)
  const activeHold = useRef(holdKey)
  const ownVote = review?.approvals.find(({ operator: name }) => name === operator.name)

  useEffect(() => {
    activeHold.current = holdKey
    return () => { activeHold.current = null }
  }, [holdKey, payoutId])

  const submission = holdKey === null || stored?.holdKey === holdKey ? stored : undefined
  const pendingAction = stored?.status === 'pending' ? stored.action : null
  const blocked = !view.visible || !review || Boolean(view.disabledReason) || pendingAction !== null
    || (submission?.status === 'done' && !submission.waitingForQuorum)
  const approveBlocked = blocked || Boolean(ownVote)
  const completed = stored?.status === 'done' && (!stored.waitingForQuorum || stored.holdKey === holdKey)
    ? stored
    : undefined

  function decide(action: Action) {
    if (!holdKey || !review || (action === 'reapprove' ? approveBlocked : blocked) || inFlight.current) return
    const quote = { round: review.round, quoteId: review.quoteId }
    operator.run(async (name) => {
      if (action === 'reapprove' && review.approvals.some(({ operator }) => operator === name)) return
      if (inFlight.current || activeHold.current !== holdKey) return
      inFlight.current = true
      setSubmission({ holdKey, action, status: 'pending' })
      try {
        const result = await (action === 'reapprove' ? api.reapprovePayout(payoutId, quote) : api.cancelPayout(payoutId, quote))
        if (activeHold.current !== holdKey) return

        const waitingForQuorum = result.state === 'needs_reapproval'
        const message = action === 'cancel'
          ? 'Cancellation recorded.'
          : waitingForQuorum
            ? null
            : 'Approved. The payout continues with a new quote.'
        if (action === 'reapprove' && !waitingForQuorum && review) {
          const names = [...new Set([...review.approvals.map((vote) => vote.operator), name])]
          if (names.length === review.requiredApprovals) setResolvedNames((previous) => ({ ...previous, [holdKey]: names }))
        }
        setSubmission({
          holdKey, action, status: 'done', waitingForQuorum, message,
          ceiling: action === 'reapprove' && !waitingForQuorum ? formatUsdcCeiling(result.ceilingUsdc) : undefined,
        })
        details.refresh()
        onDecided()
      } catch (error) {
        if (activeHold.current !== holdKey) return
        if (error instanceof ApiResponseError && error.status === 401) {
          setSubmission(undefined)
          throw error
        }
        const staleQuote = error instanceof ApiResponseError && error.status === 409
        setSubmission({ holdKey, action, status: 'error', message: decisionError(error), staleQuoteFor: staleQuote ? payoutId : undefined })
        if (staleQuote) {
          details.refresh()
          onDecided()
        }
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
    approveBlocked,
    pendingAction,
    resolvedNames,
    approvedByYou: ownVote && alreadyApproved(ownVote.at),
    review: review && {
      reason: review.reason,
      quote: formatMoney(review.quoteUsdc, 'USDC'),
      fiat: details.fiat,
      ceiling: formatUsdcCeiling(review.ceilingUsdc),
      ceilingAfterApproval: formatUsdcCeiling(review.ceilingAfterApprovalUsdc),
      exactCeiling: formatMoney(review.ceilingUsdc, 'USDC', { exact: true }),
      exactNextCeiling: formatMoney(review.ceilingAfterApprovalUsdc, 'USDC', { exact: true }),
      difference: formatUsdcDifference(review.quoteUsdc, review.ceilingUsdc),
      holderName: review.holderName,
      bankAtApproval: details.bankAtApproval,
      quorum: `${review.approvals.length} of ${review.requiredApprovals}`,
      votes: review.approvals.map(({ operator, at }) => ({ operator, at, time: formatUtcTime(at) })),
    },
    summaryFailed: view.visible && (details.summary === null || (details.summary && !review)),
    retrySummary: details.refresh,
    countdown,
    showCountdown: operator.live && !review?.approvals.length,
    waitingForSecondApproval: Boolean(review?.approvals.length && review.approvals.length < review.requiredApprovals),
    switchOperator: ownVote && operator.live ? operator.openSignIn : null,
    feedback: stored?.status === 'error' && stored.staleQuoteFor === payoutId ? stored : submission?.status === 'error' ? submission : completed?.message ? completed : undefined,
    ceiling: completed?.ceiling ? {
      label: completed.holdKey === holdKey ? 'Current USDC ceiling' : 'Last reported USDC ceiling',
      value: completed.ceiling,
    } : undefined,
    confirmationOpen: view.visible && !blocked && confirmationKey === decisionKey,
    onConfirmationChange: (open: boolean) => setConfirmationKey(open ? decisionKey ?? null : null),
    approve: () => decide('reapprove'),
    cancel() {
      setConfirmationKey(null)
      decide('cancel')
    },
  }
}
