import { useEffect, useState } from 'react'

import type { CountersignApi } from '@/data/api'
import type { Batch, Invoice } from '@/data/types'
import { useApi } from '@/data/useApi'
import { formatMoney } from '@/lib/money'

function presentBatch(batch: Batch, invoices: Map<string, Invoice>) {
  const payoutId = batch.payoutId && encodeURIComponent(batch.payoutId)
  const invoiceRows = batch.invoiceIds.map((id) => {
    const invoice = invoices.get(id)
    return {
      id,
      invoiceNumber: invoice?.invoiceNumber ?? id,
      supplier: invoice?.supplierName,
    }
  })

  return {
    batch,
    invoices: invoiceRows,
    approvalInvoices: batch.invoiceIds.flatMap((id) => {
      const invoice = invoices.get(id)
      return invoice ? [{
        id,
        invoiceNumber: invoice.invoiceNumber,
        supplier: invoice.supplierName,
        amount: formatMoney(invoice.amount, invoice.currency),
        blocked: invoice.vop.blocked,
      }] : []
    }),
    approvals: `${batch.approvals.length} of ${batch.requiredApprovals}`,
    ceiling: formatMoney(batch.ceilingUsdc, 'USDC'),
    quote: batch.quote && formatMoney(batch.quote.usdcAmount, 'USDC'),
    timelineUrl: payoutId && `/app/payouts/${payoutId}`,
    passportUrl: payoutId && batch.status === 'paid' ? `/app/passports/${payoutId}` : null,
  }
}

export type BatchRow = ReturnType<typeof presentBatch>

type BatchResult = { status: 'empty' } | { status: 'error' } | { status: 'ready'; rows: BatchRow[] }

async function loadBatches(api: CountersignApi, paidOnly: boolean): Promise<BatchResult> {
  const batches = await api.listBatches()
  const visible = paidOnly ? batches.filter(({ status, payoutId }) => status === 'paid' && payoutId) : batches
  if (visible.length === 0) return { status: 'empty' }
  const invoices = new Map((await api.listInvoices()).map((invoice) => [invoice.id, invoice]))
  return { status: 'ready', rows: visible.map((batch) => presentBatch(batch, invoices)) }
}

export function useBatches(paidOnly: boolean) {
  const api = useApi()
  const [attempt, setAttempt] = useState(0)
  const [request, setRequest] = useState<{ api: CountersignApi; attempt: number; paidOnly: boolean; result: BatchResult }>()

  useEffect(() => {
    let active = true
    const settle = (result: BatchResult) => {
      if (active) setRequest({ api, attempt, paidOnly, result })
    }
    loadBatches(api, paidOnly).then(settle, () => settle({ status: 'error' }))
    return () => { active = false }
  }, [api, attempt, paidOnly])

  if (request?.api !== api || request.attempt !== attempt || request.paidOnly !== paidOnly) {
    return { status: 'loading' } as const
  }
  const { result } = request
  if (result.status === 'error') return { status: 'error', retry: () => setAttempt((previous) => previous + 1) } as const
  return result
}
