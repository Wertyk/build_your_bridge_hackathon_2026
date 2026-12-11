import { useEffect, useRef, useState } from 'react'

import { ApiResponseError } from '@/data/api'
import type { Batch, DuplicateWarning, Invoice } from '@/data/types'
import { useApi } from '@/data/useApi'
import { useAppMode } from '@/features/demo/hooks/useAppMode'
import { useOperator } from '@/features/operator/hooks/useOperator'
import { alreadyApproved, approvalLabel } from '@/lib/approvals'
import { invoiceIdentity } from '@/lib/invoice'
import { outcomeMeta } from '@/lib/outcomes'
import { batchUrl, passportUrl } from '@/lib/records'
import { formatMoney, formatUsdcCeiling, usdcUnits } from '@/lib/money'
import { formatUtcDateTime, formatUtcTime } from '@/lib/time'
import { batchRowRecord } from '../batch-rows'
import { useQuoteCountdown } from './useQuoteCountdown'
import { useStartPayout } from './useStartPayout'

export type BatchInvoice = {
  id: string
  invoiceNumber: string
  hasInvoiceNumber: boolean
  accessibleName: string
  supplier: string
  currency: string
  outcome: Invoice['vop']['outcome']
  bankName: string | null
  requiredApprovals: number
  reviewReason: string
  amount: string
  rawAmount: string
  blocked: boolean
  duplicateWarning?: DuplicateWarning | null
}

type ApprovalState =
  | { step: 'closed' | 'creating'; batch?: undefined }
  | { step: 'conflict'; message: string; links: { href: string; label: string }[]; batch?: undefined }
  | { step: 'create-error'; message: string; batch?: undefined }
  | { step: 'review' | 'approving' | 'signed'; batch: Batch }
  | { step: 'approve-error'; message: string; batch: Batch }

export function toBatchInvoice(invoice: Invoice, fileName?: string): BatchInvoice {
  const { vop } = invoice
  return {
    id: invoice.id,
    ...invoiceIdentity(invoice.invoiceNumber, invoice.supplierName, invoice.id, fileName),
    currency: invoice.currency,
    outcome: vop.outcome,
    bankName: vop.bankName,
    requiredApprovals: vop.requiredApprovals,
    reviewReason: vop.blocked ? 'Blocked' : `${vop.requiredApprovals} approval${vop.requiredApprovals === 1 ? '' : 's'}: ${outcomeMeta[vop.outcome].label.toLowerCase()}`,
    amount: formatMoney(invoice.amount, invoice.currency),
    rawAmount: invoice.amount,
    blocked: invoice.vop.blocked,
    duplicateWarning: invoice.duplicateWarning,
  }
}

function aboveApprovedCeiling(batch: Batch | undefined) {
  return Boolean(batch?.quote && usdcUnits(batch.quote.usdcAmount) > usdcUnits(batch.ceilingUsdc))
}

export function canStartBatchPayout(batch: Batch) {
  return batch.status === 'approved' && batch.approvals.length >= batch.requiredApprovals
    && !aboveApprovedCeiling(batch)
}

export function useApproveBatch(
  rows: BatchInvoice[],
  selectedIds: string[],
  existingBatch?: Batch,
  onBatchChanged?: () => void,
  initiallyOpen = false,
) {
  const api = useApi()
  const mode = useAppMode()
  const readOnly = mode.status === 'ready' && mode.meta.mode === 'replay'
  const operator = useOperator()
  const { live } = operator
  const recordedReview = Boolean(existingBatch && readOnly)
  const [state, setState] = useState<ApprovalState>(() =>
    initiallyOpen && existingBatch && recordedReview
      ? { step: 'review', batch: existingBatch }
      : { step: 'closed' },
  )
  const [existingInvoices, setExistingInvoices] = useState<BatchInvoice[]>([])
  const requestInFlight = useRef(false)
  const batchChanged = useRef(false)
  const { step } = state
  const batch = state.batch && existingBatch?.rows.some(({ payoutId }) => payoutId) ? existingBatch : state.batch

  const countdown = useQuoteCountdown(!recordedReview && !batch?.approvals.length ? batch?.quote?.expiresAt : undefined)
  const [recordedQuote, setRecordedQuote] = useState<{ payoutId: string; at: string }>()
  const recordedPayoutId = recordedReview && batch?.status === 'paid' ? batch.payoutId : null
  useEffect(() => {
    if (!recordedPayoutId) return
    return api.subscribePayout(recordedPayoutId, (event) => {
      if (event.step === 'quoted' && !event.message?.startsWith('New price approved by')) {
        setRecordedQuote({ payoutId: recordedPayoutId, at: event.at })
      }
    })
  }, [api, recordedPayoutId])
  const canOpen = recordedReview || (live && Boolean(existingBatch || selectedIds.length))
  const available = existingBatch && live && existingInvoices.length ? existingInvoices : rows
  const invoices = batch?.invoiceIds.flatMap((id) => available.find((row) => row.id === id) ?? []) ?? []
  const invoiceDataMissing = batch !== undefined && invoices.length !== batch.invoiceIds.length
  const hasBlockedInvoices = invoices.some(({ blocked }) => blocked)
  const aboveCeiling = aboveApprovedCeiling(batch)
  const awaitingApproval = batch?.status === 'awaiting_approval' && batch.approvals.length < batch.requiredApprovals
  const ownApproval = operator.name && batch?.approvals.find(({ approver, source }) => approver === operator.name && source === 'countersign')
  const lastApproval = batch?.approvals.at(-1)
  const voteStatus = ownApproval ? awaitingApproval ? alreadyApproved(ownApproval.at) : `You approved at ${formatUtcTime(ownApproval.at)}. Batch approved.`
    : awaitingApproval && lastApproval && operator.name && batch.approvals.length === batch.requiredApprovals - 1
      ? `${lastApproval.approver} approved at ${formatUtcTime(lastApproval.at)}. Your approval completes the batch`
      : null
  const canApprove = (step === 'review' || step === 'approve-error' || step === 'signed')
    && awaitingApproval
    && !ownApproval
    && invoices.length > 0
    && !hasBlockedInvoices
    && !invoiceDataMissing
    && !aboveCeiling
    && live
  const payoutBatch = live && batch && canStartBatchPayout(batch) && !hasBlockedInvoices && !invoiceDataMissing ? batch : null
  const payout = useStartPayout(payoutBatch?.id, Boolean(payoutBatch && payoutBatch.invoiceIds.length > 1), onBatchChanged)
  const pending = step === 'creating' || step === 'approving' || payout.pending

  async function prepare() {
    if (requestInFlight.current) return

    requestInFlight.current = true
    setState({ step: 'creating' })
    try {
      if (existingBatch) {
        const latest = await api.getBatch(existingBatch.id)
        const invoices = await Promise.all(latest.invoiceIds.map((id) => api.getInvoice(id)))
        setExistingInvoices(invoices.map((invoice) => toBatchInvoice(invoice)))
        setState({ step: 'review', batch: latest })
      } else {
        const created = await api.createBatch(selectedIds)
        batchChanged.current = true
        setState({ step: 'review', batch: created })
      }
    } catch (error) {
      if (error instanceof ApiResponseError && error.status === 401 && !existingBatch) {
        setState({ step: 'closed' })
        throw error
      }
      if (error instanceof ApiResponseError && error.status === 409 && !existingBatch) {
        const latest = await Promise.allSettled(selectedIds.map((id) => api.getInvoice(id)))
        const conflicts = latest.flatMap((item) => {
          if (item.status !== 'fulfilled') return []
          const invoice = item.value
          const paid = invoice.status === 'paid'
          if (!paid && !invoice.batchId) return []
          const { accessibleName: name } = rows.find(({ id }) => id === invoice.id) ?? toBatchInvoice(invoice)
          const href = paid && invoice.payoutId ? passportUrl(invoice.payoutId)
            : invoice.batchId ? batchUrl(invoice.batchId) : null
          return [{
            message: `${name} is already ${paid ? 'paid' : 'in a batch'}.`,
            link: href ? { href, label: paid && invoice.payoutId ? 'Open passport' : 'Open batch' } : null,
          }]
        })
        batchChanged.current = true
        setState({
          step: 'conflict',
          message: conflicts.map(({ message }) => message).join(' ') || error.message,
          links: conflicts.flatMap(({ link }) => link ?? []).filter(({ href }, index, links) => links.findIndex((link) => link.href === href) === index),
        })
        return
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

    operator.run(async (name) => {
      if (batch.approvals.some(({ approver, source }) => approver === name && source === 'countersign')) return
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
    switchOperator: live && awaitingApproval && ownApproval ? operator.openSignIn : null,
    switchNotice: operator.switchNotice,
    voteStatus: live ? voteStatus : null,
    approveLabel: operator.name && batch ? `Approve as ${operator.name} · up to ${formatUsdcCeiling(batch.ceilingUsdc)}` : 'Approve batch',
    conflictLinks: step === 'conflict' ? state.links : [],
    quoteUsedAt: recordedPayoutId && recordedQuote?.payoutId === recordedPayoutId ? formatUtcTime(recordedQuote.at) : null,
    review: batch && {
      invoices: invoices.map((invoice) => ({
        ...invoice, record: batchRowRecord(batch.rows.find(({ invoiceId }) => invoiceId === invoice.id)),
      })),
      invoiceDataMissing,
      hasBlockedInvoices,
      quorum: `${batch.approvals.length} of ${batch.requiredApprovals}`,
      signatures: batch.approvals.map((approval) => ({
        approver: approval.approver,
        at: approval.at,
        label: formatUtcDateTime(approval.at),
        kind: approvalLabel(approval),
      })),
      ceiling: formatUsdcCeiling(batch.ceilingUsdc),
      exactCeiling: formatMoney(batch.ceilingUsdc, 'USDC', { exact: true }),
      aboveCeiling,
      awaitingApproval,
      awaitingSecondApproval: Boolean(awaitingApproval && batch.approvals.length),
      quote: batch.quote && {
        usdc: formatMoney(batch.quote.usdcAmount, 'USDC'),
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
