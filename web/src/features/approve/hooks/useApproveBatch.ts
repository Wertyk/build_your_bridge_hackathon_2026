import { useRef, useState } from 'react'

import type { Batch } from '@/data/types'
import { useApi } from '@/data/useApi'
import { useAppMode } from '@/features/demo/hooks/useAppMode'
import { formatMoney } from '@/lib/money'
import { formatUtcDateTime } from '@/lib/time'
import { useQuoteCountdown } from './useQuoteCountdown'

export type BatchInvoice = {
  id: string
  invoiceNumber: string
  supplier: string
  amount: string
  blocked: boolean
}

type ApprovalState =
  | { step: 'closed' | 'creating' | 'create-error'; batch?: undefined }
  | { step: 'review' | 'approving' | 'approve-error' | 'signed'; batch: Batch }

// The wire contract represents every amount as a decimal with seven fractional digits.
function usdcUnits(amount: string) {
  return BigInt(amount.replace('.', ''))
}

export function useApproveBatch(rows: BatchInvoice[], selectedIds: string[], recordedBatch?: Batch) {
  const api = useApi()
  const mode = useAppMode()
  const readOnly = mode.status === 'ready' && mode.meta.mode === 'replay'
  const live = mode.status === 'ready' && mode.meta.mode === 'live' && !recordedBatch
  const [state, setState] = useState<ApprovalState>({ step: 'closed' })
  const requestInFlight = useRef(false)
  const { step, batch } = state

  const countdown = useQuoteCountdown(batch?.quote?.expiresAt)
  const canCreate = live && selectedIds.length > 0
  const pending = step === 'creating' || step === 'approving'
  const invoices = batch?.invoiceIds.flatMap((id) => rows.find((row) => row.id === id) ?? []) ?? []
  const invoiceDataMissing = batch !== undefined && invoices.length !== batch.invoiceIds.length
  const hasBlockedInvoices = invoices.some(({ blocked }) => blocked)
  const aboveCeiling = Boolean(batch?.quote && usdcUnits(batch.quote.usdcAmount) > usdcUnits(batch.ceilingUsdc))
  const exact = Boolean(aboveCeiling && batch?.quote
    && formatMoney(batch.quote.usdcAmount, 'USDC') === formatMoney(batch.ceilingUsdc, 'USDC'))
  const canApprove = (step === 'review' || step === 'approve-error')
    && batch.status === 'awaiting_approval'
    && batch.approvals.length < batch.requiredApprovals
    && invoices.length > 0
    && !hasBlockedInvoices
    && !invoiceDataMissing
    && !aboveCeiling
    && live

  async function create() {
    if (!canCreate || requestInFlight.current) return

    requestInFlight.current = true
    setState({ step: 'creating' })
    try {
      setState({ step: 'review', batch: await api.createBatch(selectedIds) })
    } catch {
      setState({ step: 'create-error' })
    } finally {
      requestInFlight.current = false
    }
  }

  async function approve() {
    if (!batch || !canApprove || requestInFlight.current) return

    requestInFlight.current = true
    setState({ step: 'approving', batch })
    try {
      setState({ step: 'signed', batch: await api.approveBatch(batch.id) })
    } catch {
      setState({ step: 'approve-error', batch })
    } finally {
      requestInFlight.current = false
    }
  }

  function setOpen(open: boolean) {
    if (open && step === 'closed') {
      if (recordedBatch && readOnly) setState({ step: 'review', batch: recordedBatch })
      else void create()
    }
    if (!open && !requestInFlight.current) setState({ step: 'closed' })
  }

  return {
    step,
    open: step !== 'closed',
    canOpen: recordedBatch ? readOnly : canCreate,
    recordedReview: recordedBatch !== undefined,
    canApprove,
    pending,
    readOnly,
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
    retry: step === 'create-error' ? create : approve,
    error: step === 'create-error' ? 'We could not create the batch.' : 'We could not record your approval.',
  }
}
