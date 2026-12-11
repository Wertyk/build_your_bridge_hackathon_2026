import { useEffect, useState } from 'react'

import type { CountersignApi } from '@/data/api'
import type { PayoutEvent, PayoutSummary } from '@/data/types'
import { useApi } from '@/data/useApi'
import { invoiceIdentity } from '@/lib/invoice'
import { formatMoney, formatUsdcCeiling } from '@/lib/money'
import { formatUtcDateTime } from '@/lib/time'
import { hasCompletedPayout, payoutEventKey } from '../model'

export function usePayoutSummary(payoutId: string, events: readonly PayoutEvent[], live: boolean) {
  const last = events.at(-1)
  const eventKey = last && payoutEventKey(last)
  const api = useApi()
  const [revision, setRevision] = useState(0)
  const [result, setResult] = useState<{
    api: CountersignApi; payoutId: string; eventKey?: string; revision: number
    summary: PayoutSummary | null; bankAtApproval?: string | null
  }>()
  const [settlement, setSettlement] = useState<{ api: CountersignApi; payoutId: string; usdcAmount: string }>()
  const latest = result?.api === api && result.payoutId === payoutId ? result : undefined
  const fresh = latest?.eventKey === eventKey && latest?.revision === revision
  const summary = latest?.summary
  // The replay summary is already final, so only its stream can advance the replay to Paid.
  const paid = hasCompletedPayout(events, live ? summary : undefined)
  const paidUsdc = paid && settlement?.api === api && settlement.payoutId === payoutId ? settlement.usdcAmount : undefined

  useEffect(() => {
    let active = true
    const request = { api, payoutId, eventKey, revision }
    api.getPayout(payoutId).then((summary) => {
      if (!active) return
      setResult({ ...request, summary })
      if (summary.decision?.holderName) {
        api.getInvoice(summary.invoiceId).then(({ vop }) => {
          if (active) setResult({ ...request, summary, bankAtApproval: vop.bankName })
        }, () => {})
      }
    }, () => {
      if (active) setResult({ ...request, summary: null })
    })
    return () => { active = false }
  }, [api, payoutId, eventKey, revision])

  useEffect(() => {
    if (!paid) return
    let active = true
    api.listPassports().then((records) => {
      const match = records.find((record) => record.payoutId === payoutId)
      if (active && match) setSettlement({ api, payoutId, usdcAmount: match.usdcAmount })
    }, () => {})
    return () => { active = false }
  }, [api, payoutId, paid])

  const identity = summary && invoiceIdentity(summary.invoiceNumber, summary.supplierName, summary.invoiceId)
  return {
    summary: fresh ? summary : undefined,
    paid,
    bankAtApproval: fresh ? latest?.bankAtApproval : null,
    identity,
    fiat: summary && formatMoney(summary.fiatAmount, summary.fiatCurrency),
    paidUsdc: paidUsdc && formatMoney(paidUsdc, 'USDC'),
    ceiling: summary && formatUsdcCeiling(summary.approvedCeilingUsdc),
    exactCeiling: summary && formatMoney(summary.approvedCeilingUsdc, 'USDC', { exact: true }),
    paidTime: paid && summary?.paidAt ? formatUtcDateTime(summary.paidAt) : null,
    refresh: () => setRevision((value) => value + 1),
  }
}
