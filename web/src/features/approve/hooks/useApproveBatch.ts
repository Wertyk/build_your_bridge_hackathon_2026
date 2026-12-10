import { useRef, useState } from 'react'

import { ApiResponseError } from '@/data/api'
import type { Batch, DuplicateWarning, Invoice } from '@/data/types'
import { useApi } from '@/data/useApi'
import { useAppMode } from '@/features/demo/hooks/useAppMode'
import { useOperator } from '@/features/operator/hooks/useOperator'
import { formatMoney } from '@/lib/money'
import { formatUtcDateTime } from '@/lib/time'
import { useQuoteCountdown } from './useQuoteCountdown'
import { useStartPayout } from './useStartPayout'

export type BatchInvoice = {
  id: string
  invoiceNumber: string
  supplier: string
  amount: string
  blocked: boolean
  duplicateWarning?: DuplicateWarning | null
}

type ApprovalState =
  | { step: 'closed' | 'creating'; batch?: undefined }
  | { step: 'create-error'; message: string; batch?: undefined }
  | { step: 'review' | 'approving' | 'signed'; batch: Batch }
  | { step: 'approve-error'; message: string; batch: Batch }

export function toBatchInvoice(invoice: Invoice): BatchInvoice {
  return {
    id: invoice.id,
    invoiceNumber: invoice.invoiceNumber,
    supplier: invoice.supplierName,
    amount: formatMoney(invoice.amount, invoice.currency),
    blocked: invoice.vop.blocked,
    duplicateWarning: invoice.duplicateWarning,
  }
}

// The wire contract represents every amount as a decimal with seven fractional digits.
function usdcUnits(amount: string) {
  return BigInt(amount.replace('.', ''))
}

function aboveApprovedCeiling(batch: Batch | undefined) {
  return Boolean(batch?.quote && usdcUnits(batch.quote.usdcAmount) > usdcUnits(batch.ceilingUsdc))
}

export function canStartBatchPayout(batch: Batch) {
  return batch.status === 'approved' && batch.approvals.length >= batch.requiredApprovals
    && batch.invoiceIds.length === 1 && !aboveApprovedCeiling(batch)
}

export function useApproveBatch(
  rows: BatchInvoice[],
  selectedIds: string[],
  existingBatch?: Batch,
  onBatchChanged?: () => void,
) {
  const api = useApi()
  const mode = useAppMode()
  const readOnly = mode.status === 'ready' && mode.meta.mode === 'replay'
  const operator = useOperator()
  const { live } = operator
  const recordedReview = Boolean(existingBatch && readOnly)
  const [state, setState] = useState<ApprovalState>({ step: 'closed' })
  const [existingInvoices, setExistingInvoices] = useState<BatchInvoice[]>([])
  const requestInFlight = useRef(false)
  const batchChanged = useRef(false)
  const { step, batch } = state

  const countdown = useQuoteCountdown(batch?.quote?.expiresAt)
  const canOpen = recordedReview || (live && Boolean(existingBatch || selectedIds.length))
  const available = existingBatch && live ? existingInvoices : rows
  const invoices = batch?.invoiceIds.flatMap((id) => available.find((row) => row.id === id) ?? []) ?? []
  const invoiceDataMissing = batch !== undefined && invoices.length !== batch.invoiceIds.length
  const hasBlockedInvoices = invoices.some(({ blocked }) => blocked)
  const aboveCeiling = aboveApprovedCeiling(batch)
  const exact = Boolean(aboveCeiling && batch?.quote
    && formatMoney(batch.quote.usdcAmount, 'USDC') === formatMoney(batch.ceilingUsdc, 'USDC'))
  const awaitingApproval = batch?.status === 'awaiting_approval' && batch.approvals.length < batch.requiredApprovals
  const canApprove = (step === 'review' || step === 'approve-error' || step === 'signed')
    && awaitingApproval
    && invoices.length > 0
    && !hasBlockedInvoices
    && !invoiceDataMissing
    && !aboveCeiling
    && live
  const payoutBatch = live && batch && canStartBatchPayout(batch) && !hasBlockedInvoices && !invoiceDataMissing ? batch : null
  const payout = useStartPayout(payoutBatch?.id)
  const pending = step === 'creating' || step === 'approving' || payout.pending

  async function prepare() {
    if (requestInFlight.current) return

    requestInFlight.current = true
    setState({ step: 'creating' })
    try {
      if (existingBatch) {
        const latest = await api.getBatch(existingBatch.id)
        const invoices = await Promise.all(latest.invoiceIds.map((id) => api.getInvoice(id)))
        setExistingInvoices(invoices.map(toBatchInvoice))
        setState({ step: 'review', batch: latest })
      } else {
        setState({ step: 'review', batch: await api.createBatch(selectedIds) })
      }
    } catch (error) {
      if (error instanceof ApiResponseError && error.status === 401 && !existingBatch) {
        setState({ step: 'closed' })
        throw error
      }
      setState({
        step: 'create-error',
        message: error instanceof ApiResponseError
          ? error.message
          : existingBatch ? 'We could not load the batch.' : 'We could not create the batch.',
      })
    } finally {
      requestInFlight.current = false
    }
  }

  function openLive() {
    if (existingBatch) void prepare()
    else operator.run(prepare)
  }

  function approve() {
    if (!batch || !canApprove || requestInFlight.current) return

    operator.run(async () => {
      if (requestInFlight.current) return
      requestInFlight.current = true
      setState({ step: 'approving', batch })
      try {
        const approved = await api.approveBatch(batch.id)
        batchChanged.current = true
        setState({ step: 'signed', batch: approved })
      } catch (error) {
        if (error instanceof ApiResponseError && error.status === 401) {
          setState({ step: 'review', batch })
          throw error
        }
        setState({
          step: 'approve-error',
          batch,
          message: error instanceof ApiResponseError ? error.message : 'We could not record your approval.',
        })
      } finally {
        requestInFlight.current = false
      }
    })
  }

  function setOpen(open: boolean) {
    if (open && step === 'closed') {
      if (recordedReview && existingBatch) setState({ step: 'review', batch: existingBatch })
      else if (canOpen) openLive()
    }
    if (!open && !pending && !requestInFlight.current) {
      setState({ step: 'closed' })
      if (batchChanged.current) onBatchChanged?.()
      batchChanged.current = false
    }
  }

  return {
    step,
    open: step !== 'closed',
    suspended: operator.request !== null,
    canOpen,
    recordedReview,
    existingReview: Boolean(existingBatch),
    canApprove,
    pending,
    readOnly,
    payout: payoutBatch ? payout : null,
    switchOperator: live && step === 'signed' && awaitingApproval && operator.signedIn ? operator.openSignIn : null,
    review: batch && {
      invoices,
      invoiceDataMissing,
      hasBlockedInvoices,
      quorum: `${batch.approvals.length} of ${batch.requiredApprovals}`,
      signatures: batch.approvals.map(({ approver, at }) => ({
        approver,
        at,
        label: formatUtcDateTime(at),
      })),
      ceiling: formatMoney(batch.ceilingUsdc, 'USDC', { exact }),
      aboveCeiling,
      awaitingApproval,
      multiInvoice: live && batch.status === 'approved' && batch.invoiceIds.length > 1,
      quote: batch.quote && {
        usdc: formatMoney(batch.quote.usdcAmount, 'USDC', { exact }),
        fiat: formatMoney(batch.quote.fiatAmount, batch.quote.fiatCurrency),
        countdown,
      },
      approvalConfirmation: batch.status === 'approved'
        ? 'Batch approved'
        : batch.approvals.length < batch.requiredApprovals
          ? 'Approval recorded. Waiting for another approver.'
          : 'Approval recorded.',
    },
    setOpen,
    approve,
    retry: step === 'create-error' ? openLive : approve,
    error: 'message' in state ? state.message : null,
  }
}
