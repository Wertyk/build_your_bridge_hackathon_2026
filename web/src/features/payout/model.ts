import type { ApiMeta, GaianStatus, PayoutEvent, PayoutState, PayoutSummary, StellarStatus, XdrCheck, Approval } from '@/data/types'
import { stellarTransactionUrl } from '@/lib/records'
import { formatUtcDateTime } from '@/lib/time'

const stageLabels: Record<PayoutState, string> = {
  approved: 'Batch approved',
  withdrawal_requested: 'Treasury withdrawal requested (Fystack)',
  vault_funded: 'Payout vault funded',
  quoted: 'Gaian quote',
  needs_reapproval: 'Waiting for an operator decision',
  ordered: 'Gaian order created',
  xdr_verified: 'Transaction checked before signing',
  signed: 'Signed by the vault',
  submitted: 'Sent to Stellar',
  gaian_verified: 'Gaian verified the deposit',
  completed: 'Paid',
  remainder_returned: 'Unused USDC returned to the treasury',
  failed: 'Payout failed',
  expired: 'Payout expired',
  cancelled: 'Cancelled by an operator',
}

const plannedStages = [
  'withdrawal_requested', 'vault_funded', 'quoted', 'ordered', 'xdr_verified',
  'signed', 'submitted', 'stellar_confirmed', 'gaian_verified', 'completed', 'remainder_returned',
] as const

type PlannedStage = typeof plannedStages[number]
type Requote = { at: string; label: string }
type TerminalStep = { label: string; at: string; message?: string | null }

const xdrCheckLabels = new Map([
  ['network', 'Network is the expected Stellar network'],
  ['operation_count', 'Exactly one operation'],
  ['operation_type', 'Operation is a payment'],
  ['source', 'Paid from the payout vault'],
  ['destination', 'Paid to the Gaian deposit address from the order'],
  ['asset', 'Asset is USDC from the expected issuer'],
  ['amount', 'Amount equals the order amount'],
  ['memo_type', 'Memo is text'],
  ['memo', 'Memo equals the order memo'],
  ['timebounds', 'Expires no later than the order'],
])

export type Status = {
  label: string
  tone: 'neutral' | 'info' | 'warning' | 'success' | 'danger'
}

const cancelled: Status = { label: 'Payout cancelled', tone: 'danger' }

const stellarStatuses: Record<StellarStatus, Status> = {
  none: { label: 'Not submitted', tone: 'neutral' },
  submitted: { label: 'Submitted', tone: 'info' },
  confirmed: { label: 'Confirmed', tone: 'success' },
  failed: { label: 'Failed', tone: 'danger' },
}

const gaianStatuses: Record<GaianStatus, Status> = {
  none: { label: 'Not started', tone: 'neutral' },
  pending: { label: 'Pending', tone: 'warning' },
  awaiting_deposit: { label: 'Awaiting deposit', tone: 'warning' },
  payment_received: { label: 'Payment received', tone: 'info' },
  verified: { label: 'Deposit verified', tone: 'info' },
  queued: { label: 'Queued', tone: 'info' },
  processing: { label: 'Processing', tone: 'info' },
  completed: { label: 'Completed', tone: 'success' },
  failed: { label: 'Failed', tone: 'danger' },
  cancelled: { label: 'Cancelled', tone: 'danger' },
  expired: { label: 'Expired', tone: 'danger' },
}

export type SettlementStatuses = { stellar: Status; gaian: Status }

export type TimelineStage = {
  id: string
  label: string
  state: 'pending' | 'unreported' | 'done' | 'failed' | 'warning'
  current?: boolean
  pendingText?: string
  at?: string
  time?: string
  sameTransaction?: boolean
  transaction?: { url: string; hash: string }
  orderId?: string | null
  requotes?: Requote[]
  terminal?: TerminalStep
  notice?: { message: string; at: string; time: string }
  checks?: (XdrCheck & { label: string })[]
}

function didFail(step: PayoutState | null | undefined) {
  return step === 'failed' || step === 'expired' || step === 'cancelled'
}

function stepKey(event: PayoutEvent) {
  return event.step === 'submitted' && event.stellarStatus === 'confirmed' ? 'stellar_confirmed' : event.step
}

export function payoutEventKey(event: PayoutEvent) {
  // A submitted event and its Stellar confirmation can share a timestamp.
  return `${stepKey(event)}:${event.at}:${event.message ?? ''}`
}

export function decisionView(events: readonly PayoutEvent[], mode: ApiMeta['mode'] | undefined, hasOperator: boolean) {
  const last = events.at(-1)
  if (last?.step !== 'needs_reapproval') return { visible: false } as const

  let disabledReason = null
  if (mode === 'replay') disabledReason = 'Read-only demo: decisions are disabled.'
  else if (mode !== 'live') disabledReason = 'Payout decisions require verified live mode.'
  else if (!hasOperator) disabledReason = 'Sign in as an operator to decide.'

  return { visible: true, holdKey: payoutEventKey(last), reason: last.message, disabledReason } as const
}

export function requoteApprovalCount(event: PayoutEvent) {
  const match = /^New price approved by (\d+) operators?$/.exec(event.message ?? '')
  return match ? Number(match[1]) : 0
}

export function recordedRequoteSigners(events: readonly PayoutEvent[], approvals: readonly Approval[]) {
  const votes = approvals.filter(({ kind }) => kind === 'reapproval')
    .toSorted((left, right) => Date.parse(left.at) - Date.parse(right.at))
  let previousResolution = -Infinity
  const signers: Record<string, string[]> = {}
  for (const event of events) {
    const count = requoteApprovalCount(event)
    if (!count) continue
    const resolution = Date.parse(event.at)
    const names = votes
      .filter(({ at }) => Date.parse(at) > previousResolution && Date.parse(at) <= resolution)
      .slice(-count)
      .map(({ approver }) => approver)
    if (new Set(names).size === count) signers[payoutEventKey(event)] = names
    previousResolution = resolution
  }
  return signers
}

function isCompletedState(state: string | undefined) {
  return state === 'completed' || state === 'paid'
}

export function hasCompletedPayout(events: readonly PayoutEvent[], summary?: PayoutSummary | null) {
  if (didFail(summary?.state) || didFail(summary?.outcome) || events.some(({ step }) => didFail(step))) return false

  return events.some(({ step }) => step === 'completed')
    || isCompletedState(summary?.state)
    || (summary?.state === 'remainder_returned' && summary.outcome === 'completed')
}

export function presentTimeline(
  events: readonly PayoutEvent[],
  resolvedNames: Record<string, string[]> = {},
  network?: string,
  paid = hasCompletedPayout(events),
) {
  const reached = new Map<string, PayoutEvent>()
  const requotes: Requote[] = []
  let holdKey: string | undefined
  let terminal: PayoutEvent | undefined
  let terminalStage: PlannedStage = 'withdrawal_requested'
  let checkEvent: PayoutEvent | undefined
  let orderId: string | null = null
  let currentStage: PlannedStage = 'withdrawal_requested'
  const last = events.at(-1)

  for (const event of events) {
    if (event.orderId) orderId = event.orderId
    if (event.xdrChecks?.length) checkEvent = event

    const resolved = requoteApprovalCount(event)
    if (resolved) {
      const names = holdKey && resolvedNames[holdKey]
      const fallback = resolvedNames[payoutEventKey(event)]
      const known = names || fallback
      requotes.push({
        at: event.at,
        label: known?.length === resolved
          ? `Re-quoted · approved by ${known.join(', ')}`
          : `Re-quoted · New quote approved by ${resolved} ${resolved === 1 ? 'operator' : 'operators'}`,
      })
      holdKey = undefined
      currentStage = 'quoted'
      continue
    }

    if (event.step === 'needs_reapproval') {
      holdKey = payoutEventKey(event)
      currentStage = 'quoted'
    } else if (didFail(event.step)) {
      terminal = event
      terminalStage = event.xdrChecks?.length ? 'xdr_verified' : currentStage
      currentStage = terminalStage
    } else {
      const key = stepKey(event)
      if (key !== 'approved') {
        // A notice (a retry or a re-quote) repeats a stage already reached: keep when it happened.
        if (!(event.message && reached.has(key))) reached.set(key, event)
        currentStage = key as PlannedStage
      }
    }
  }

  const notice = last?.message && !didFail(last.step) && last.step !== 'needs_reapproval' && !requoteApprovalCount(last)
    ? { message: last.message, at: last.at, time: formatUtcDateTime(last.at, true) }
    : undefined
  // The server returns to vault_funded while it requests a replacement quote.
  const noticeStage = last?.step === 'vault_funded' && notice?.message === 'Quote expired. Requesting a new price.'
    ? 'quoted'
    : currentStage
  const wasCancelled = terminal?.step === 'cancelled'
  const stopped = Boolean(terminal || last?.step === 'needs_reapproval' || last?.step === 'remainder_returned')
  const stageIndex = Math.max(
    paid ? plannedStages.indexOf('completed') : last && last.step !== 'approved' ? plannedStages.indexOf(currentStage) : -1,
    ...Array.from(reached.keys(), (key) => plannedStages.findIndex((stage) => stage === key)),
  )
  const paymentHash = reached.get('stellar_confirmed')?.txHash
  const stages = plannedStages.map<TimelineStage>((id, index) => {
    const event = reached.get(id)
    const current = Boolean(last && id === currentStage)
    const label = id === 'stellar_confirmed' ? 'Confirmed on Stellar'
      : id === 'completed' && !paid ? 'Payout completion'
      : id === 'remainder_returned' && wasCancelled && event ? 'All USDC returned to the treasury'
      : stageLabels[id]
    const problem = id === terminalStage && terminal
    const state = problem ? 'failed' : id === 'quoted' && holdKey ? 'warning'
      : (id === 'completed' ? paid : event || (id === 'quoted' && requotes.length > 0)) ? 'done'
      : index < stageIndex ? 'unreported' : 'pending'
    const at = event?.at
    const hash = event?.txHash
    const showHash = id === 'stellar_confirmed' || index < plannedStages.indexOf('signed') || id === 'remainder_returned'
    const sameTransaction = Boolean(hash && hash === paymentHash && index > plannedStages.indexOf('stellar_confirmed'))
    return {
      id, label, state, current, at, time: at && formatUtcDateTime(at, true),
      pendingText: state === 'pending' ? terminal ? 'No event recorded' : 'Awaiting update' : undefined,
      sameTransaction,
      transaction: hash && showHash && !sameTransaction ? { hash, url: stellarTransactionUrl(hash, network) } : undefined,
      orderId: id === 'ordered' ? orderId : null,
      terminal: problem ? { label: stageLabels[problem.step], at: problem.at, message: problem.message } : undefined,
      notice: id === noticeStage ? notice : undefined,
      requotes: id === 'quoted' ? requotes : undefined,
      checks: id === 'xdr_verified' ? checkEvent?.xdrChecks?.map((check) => ({
        ...check, label: xdrCheckLabels.get(check.name) ?? check.name,
      })) : undefined,
    }
  })

  return {
    stages, hasPassport: paid, stopped, stageNumber: stageIndex + 1, stageCount: plannedStages.length, outcome: wasCancelled ? cancelled : undefined,
    statuses: last && {
      stellar: stellarStatuses[last.stellarStatus],
      gaian: gaianStatuses[last.gaianStatus],
    },
  }
}
