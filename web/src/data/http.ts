import type { CountersignApi } from './api'
import type { PayoutEvent } from './types'

async function requestJson<T>(url: string, options?: RequestInit): Promise<T> {
  const response = await fetch(url, options)
  if (!response.ok) {
    throw new Error(`Request to ${url} failed with status ${response.status}`)
  }
  return response.json()
}

export const httpApi: CountersignApi = {
  listInvoices() {
    return requestJson('/api/invoices')
  },
  getInvoice(id) {
    return requestJson(`/api/invoices/${encodeURIComponent(id)}`)
  },
  createBatch(invoiceIds) {
    return requestJson('/api/batches', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ invoiceIds }),
    })
  },
  getBatch(id) {
    return requestJson(`/api/batches/${encodeURIComponent(id)}`)
  },
  approveBatch(id) {
    return requestJson(`/api/batches/${encodeURIComponent(id)}/approve`, { method: 'POST' })
  },
  startPayout(batchId, idempotencyKey) {
    return requestJson(`/api/batches/${encodeURIComponent(batchId)}/payout`, {
      method: 'POST',
      headers: { 'X-Idempotency-Key': idempotencyKey },
    })
  },
  subscribePayout(id, onEvent) {
    const stream = new EventSource(`/api/payouts/${encodeURIComponent(id)}/events`)
    stream.onmessage = (event: MessageEvent<string>) => {
      const payoutEvent: PayoutEvent = JSON.parse(event.data)
      onEvent(payoutEvent)
    }
    return () => {
      stream.onmessage = null
      stream.close()
    }
  },
  getPassport(id) {
    return requestJson(`/api/passports/${encodeURIComponent(id)}`)
  },
  passportCsvUrl(id) {
    return `/api/passports/${encodeURIComponent(id)}/csv`
  },
}
