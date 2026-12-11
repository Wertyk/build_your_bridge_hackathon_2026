import { useEffect, useState } from 'react'

import type { CountersignApi } from '@/data/api'
import type { Approval, Batch, Invoice, PassportSummary, PayoutSummary } from '@/data/types'
import { useApi } from '@/data/useApi'
import { batchRowRecord, batchTotal } from '@/features/approve/batch-rows'
import { toBatchInvoice } from '@/features/approve/hooks/useApproveBatch'
import { formatMoney, formatUsdcCeiling, sumMoney, usdcUnits } from '@/lib/money'
import { formatUtcTime } from '@/lib/time'

function presentBatch(
  batch: Batch, invoices: Map<string, Invoice>, payouts: Map<string, PayoutSummary>,
  passports: Map<string, PassportSummary>, signedAgain: Map<string, Approval[]>,
) {
  const rows = new Map(batch.rows.map((row) => [row.invoiceId, row]))
  const invoiceRows = batch.invoiceIds.map((id) => {
    const invoice = invoices.get(id)
    return {
      id,
      invoice: invoice && toBatchInvoice(invoice),
      record: batchRowRecord(rows.get(id)),
    }
  })
  const approvalInvoices = invoiceRows.flatMap(({ invoice }) => invoice ?? [])
  const payoutIds = batch.rows.flatMap(({ payoutId }) => payoutId ?? [])
  const payoutSummaries = payoutIds.flatMap((id) => payouts.get(id) ?? [])
  const allCeilingsAvailable = payoutSummaries.length === batch.invoiceIds.length
  const currentCeiling = allCeilingsAvailable
    ? sumMoney(payoutSummaries.map(({ approvedCeilingUsdc }) => approvedCeilingUsdc))
    : batch.ceilingUsdc
  const paidAmounts = payoutIds.flatMap((id) => passports.get(id)?.usdcAmount ?? [])
  const reapprovals = payoutIds.flatMap((id) => signedAgain.get(id) ?? [])
  const ceilingChanged = usdcUnits(currentCeiling) !== usdcUnits(batch.ceilingUsdc)
  const followsBatchCeiling = batch.invoiceIds.length > 1 || batch.id === payoutIds[0]

  return {
    batch,
    invoices: invoiceRows,
    approvalInvoices,
    approvals: [...batch.approvals, ...reapprovals].map(({ approver, at, kind }) => ({
      approver, at, time: formatUtcTime(at), reapproved: kind === 'reapproval',
    })),
    ceiling: formatUsdcCeiling(currentCeiling),
    exactCeiling: formatMoney(currentCeiling, 'USDC', { exact: true }),
    reapproved: reapprovals.length > 0 || (ceilingChanged && followsBatchCeiling),
    fiat: approvalInvoices.length === batch.invoiceIds.length ? batchTotal(approvalInvoices) : null,
    paid: paidAmounts.length ? formatMoney(sumMoney(paidAmounts), 'USDC') : null,
    quote: batch.quote && formatMoney(batch.quote.usdcAmount, 'USDC'),
  }
}

export type BatchRow = ReturnType<typeof presentBatch>
type BatchResult = { status: 'empty' } | { status: 'error' } | { status: 'ready'; rows: BatchRow[] }

async function loadBatches(api: CountersignApi, signedAgain: Map<string, Approval[]>): Promise<BatchResult> {
  const batches = await api.listBatches()
  if (!batches.length) return { status: 'empty' }

  const payoutIds = [...new Set(batches.flatMap(({ rows }) => rows.flatMap(({ payoutId }) => payoutId ?? [])))]
  const paidIds = [...new Set(batches.flatMap(({ rows }) =>
    rows.flatMap((row) => (row.outcome ?? row.state) === 'completed' ? row.payoutId ?? [] : []),
  ))]
  const [invoiceList, summaries, passportList] = await Promise.all([
    api.listInvoices(),
    Promise.all(payoutIds.map((id) => api.getPayout(id).catch(() => null))),
    paidIds.length ? api.listPassports().catch(() => []) : [],
  ])
  const payouts = new Map(summaries.flatMap((summary) => summary ? [[summary.id, summary] as const] : []))
  const passports = new Map(passportList.map((passport) => [passport.payoutId, passport]))
  const invoices = new Map(invoiceList.map((invoice) => [invoice.id, invoice]))
  // Read the passport's named reapproval evidence for completed rows.
  await Promise.all(paidIds.filter((id) => !signedAgain.has(id)).map(async (id) => {
    const passport = await api.getPassport(id).catch(() => null)
    if (passport) signedAgain.set(id, passport.approvals.filter(({ kind }) => kind === 'reapproval'))
  }))
  return { status: 'ready', rows: batches.map((batch) => presentBatch(batch, invoices, payouts, passports, signedAgain)) }
}

export function useBatches() {
  const api = useApi()
  const [attempt, setAttempt] = useState(0)
  const [request, setRequest] = useState<{ api: CountersignApi; attempt: number; result: BatchResult }>()

  useEffect(() => {
    let active = true
    let timer: ReturnType<typeof setTimeout> | undefined
    const signedAgain = new Map<string, Approval[]>()
    async function refresh() {
      const result = await loadBatches(api, signedAgain).catch(() => ({ status: 'error' } as const))
      if (!active) return
      setRequest({ api, attempt, result })
      if (result.status === 'ready' && result.rows.some(({ batch }) => batch.status === 'paying' || batch.status === 'needs_decision')) {
        timer = setTimeout(refresh, 3000)
      }
    }
    void refresh()
    return () => { active = false; clearTimeout(timer) }
  }, [api, attempt])

  if (request?.api !== api || request.attempt !== attempt) return { status: 'loading' } as const
  const { result } = request
  if (result.status === 'error') return { status: 'error', retry: () => setAttempt((previous) => previous + 1) } as const
  return result
}
