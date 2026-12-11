import type { Batch, Invoice } from '@/data/types'
import { formatMoney, sumMoney } from '@/lib/money'
import { passportUrl, payoutUrl } from '@/lib/records'

export function batchTotal(invoices: readonly { currency: string; rawAmount: string }[]) {
  const groups = new Map<string, string[]>()
  for (const { currency, rawAmount } of invoices) {
    const amounts = groups.get(currency)
    if (amounts) amounts.push(rawAmount)
    else groups.set(currency, [rawAmount])
  }
  return Array.from(groups, ([currency, amounts]) => formatMoney(sumMoney(amounts), currency)).join(' · ')
}

export function batchRowRecord(row: Batch['rows'][number] | undefined) {
  if (!row?.payoutId) return null
  const { payoutId, outcome, state } = row
  let status: Invoice['status'] = 'paying'
  switch (outcome ?? state) {
    case 'approved': status = 'in_batch'; break
    case 'completed': status = 'paid'; break
    case 'needs_reapproval': status = 'needs_decision'; break
    case 'failed':
    case 'expired': status = 'failed'; break
    case 'cancelled': status = 'cancelled'; break
  }
  return {
    status,
    payout: payoutUrl(payoutId),
    passport: status === 'paid' ? passportUrl(payoutId) : null,
  }
}

export type BatchRowRecord = NonNullable<ReturnType<typeof batchRowRecord>>
