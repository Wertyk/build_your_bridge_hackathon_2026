import { useEffect, useState } from 'react'

import type { CountersignApi } from '@/data/api'
import type { PassportSummary } from '@/data/types'
import { useApi } from '@/data/useApi'
import { useAppMode } from '@/features/demo/hooks/useAppMode'
import { invoiceIdentity } from '@/lib/invoice'
import { formatMoney } from '@/lib/money'
import { passportUrl, stellarTransactionUrl } from '@/lib/records'
import { formatUtcDateTime } from '@/lib/time'

function presentPassportRow(record: PassportSummary, network?: string) {
  return {
    ...invoiceIdentity(record.invoiceNumber, record.supplierName, record.payoutId),
    id: record.payoutId,
    href: passportUrl(record.payoutId),
    fiat: formatMoney(record.fiatAmount, record.fiatCurrency),
    usdc: formatMoney(record.usdcAmount, 'USDC'),
    at: record.paidAt,
    date: record.paidAt && formatUtcDateTime(record.paidAt),
    hash: record.paymentTxHash,
    paymentUrl: stellarTransactionUrl(record.paymentTxHash, network),
  }
}

export type PassportRow = ReturnType<typeof presentPassportRow>

export function usePassports() {
  const api = useApi()
  const mode = useAppMode()
  const [attempt, setAttempt] = useState(0)
  const [result, setResult] = useState<{ api: CountersignApi; attempt: number; records: PassportSummary[] | null }>()

  useEffect(() => {
    let active = true
    const settle = (records: PassportSummary[] | null) => {
      if (active) setResult({ api, attempt, records })
    }
    api.listPassports().then(settle, () => settle(null))
    return () => { active = false }
  }, [api, attempt])

  if (result?.api !== api || result.attempt !== attempt) return { status: 'loading' } as const
  if (result.records === null) return { status: 'error', retry: () => setAttempt((value) => value + 1) } as const
  if (!result.records.length) return { status: 'empty' } as const
  const network = mode.status === 'ready' ? mode.meta.network : undefined
  return { status: 'ready', rows: result.records.map((record) => presentPassportRow(record, network)) } as const
}
