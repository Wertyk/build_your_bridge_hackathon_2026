import type { ApiMeta, GaianStatus, PayoutEvent, PayoutState, StellarStatus, XdrCheck } from '@/data/types'
import { createStepTimeFormatter } from '@/lib/time'

const stageLabels: Record<PayoutState, string> = {
  approved: 'Batch approved',
  withdrawal_requested: 'Treasury withdrawal requested (Fystack)',
  vault_funded: 'Payout vault funded',
  quoted: 'Gaian quote',
  needs_reapproval: 'Waiting for an operator decision',
  ordered: 'Gaian order created',
  xdr_verified: 'XDR checked',
  signed: 'Signed by the vault',
  submitted: 'Sent to Stellar',
  gaian_verified: 'Gaian verified the deposit',
  completed: 'Paid to the bank account',
  remainder_returned: 'Unused USDC returned to the treasury',
  failed: 'Payout failed',
  expired: 'Payout expired',
  cancelled: 'Cancelled by an operator',
}

const plannedStages: PayoutState[] = [
  'withdrawal_requested', 'vault_funded', 'quoted', 'ordered', 'xdr_verified',
  'signed', 'submitted', 'gaian_verified', 'completed', 'remainder_returned',
]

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
  verified: { label: 'Deposit verified', tone: 'success' },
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
  state: 'pending' | 'reached' | 'confirmed' | 'success' | 'failed' | 'warning'
  current?: boolean
  at?: string
  time?: string
  transaction?: { href: string; hash: string; shortHash: string }
  orderId?: string | null
  message?: string | null
  previousStage?: string
  checks?: (XdrCheck & { label: string })[]
}

const localTime = createStepTimeFormatter()

function didFail(step: PayoutState | undefined) {
  return step === 'failed' || step === 'expired'
}

function isStellarConfirmation(event: PayoutEvent) {
  return event.step === 'submitted' && event.stellarStatus === 'confirmed'
}

function stageLabel(event: PayoutEvent, wasCancelled = false) {
  if (wasCancelled && event.step === 'remainder_returned') return 'All USDC returned to the treasury'
  return isStellarConfirmation(event) ? 'Confirmed on Stellar' : stageLabels[event.step]
}

function stageState(event: PayoutEvent): TimelineStage['state'] {
  if (didFail(event.step) || event.step === 'cancelled') return 'failed'
  if (event.step === 'needs_reapproval') return 'warning'
  if (isStellarConfirmation(event)) return 'confirmed'
  if (event.step === 'completed' || event.step === 'remainder_returned') return 'success'
  return 'reached'
}

export function payoutEventKey(event: PayoutEvent) {
  // The recording can send and confirm on Stellar at the same timestamp.
  return `${isStellarConfirmation(event) ? 'stellar_confirmed' : event.step}:${event.at}`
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

export function presentTimeline(events: readonly PayoutEvent[]) {
  const last = events.at(-1)
  const cancellationIndex = events.findIndex(({ step }) => step === 'cancelled')
  const wasCancelled = cancellationIndex !== -1
  const statuses: SettlementStatuses | undefined = last && {
    stellar: stellarStatuses[last.stellarStatus],
    gaian: gaianStatuses[last.gaianStatus],
  }
  const stages = events.map<TimelineStage>((event, index) => {
    const { step, at, txHash, orderId, message, xdrChecks } = event
    const previous = events[index - 1]
    return {
      id: payoutEventKey(event),
      label: stageLabel(event, wasCancelled && index > cancellationIndex),
      state: stageState(event),
      current: index === events.length - 1,
      at,
      time: localTime.format(new Date(at)),
      transaction: txHash ? {
        href: `https://stellar.expert/explorer/testnet/tx/${encodeURIComponent(txHash)}`,
        hash: txHash,
        shortHash: `${txHash.slice(0, 8)}…${txHash.slice(-6)}`,
      } : undefined,
      orderId,
      message: didFail(step) || step === 'cancelled' || (step === 'needs_reapproval' && index !== events.length - 1)
        ? message
        : undefined,
      previousStage: didFail(step) && previous && !didFail(previous.step) ? stageLabel(previous) : undefined,
      checks: xdrChecks?.map((check) => ({ ...check, label: xdrCheckLabels.get(check.name) ?? check.name })),
    }
  })

  const hasPassport = !wasCancelled && events.some(({ step, gaianStatus }) =>
    step === 'completed' || (step === 'remainder_returned' && gaianStatus === 'completed'),
  )
  const stopped = wasCancelled || didFail(last?.step) || last?.step === 'needs_reapproval' || last?.step === 'remainder_returned'
  if (!stopped && !hasPassport) {
    const lastPlannedIndex = Math.max(-1, ...events.map(({ step }) => plannedStages.indexOf(step)))
    for (const step of plannedStages.slice(lastPlannedIndex + 1)) {
      stages.push({ id: step, label: stageLabels[step], state: 'pending' })
    }
  }

  return { stages, statuses, hasPassport, stopped, outcome: wasCancelled ? cancelled : undefined }
}
