import { ApiResponseError, type CountersignApi } from './api'
import type { PayoutEvent } from './types'

async function requestJson<T>(url: string, options?: RequestInit): Promise<T> {
  const response = await fetch(url, options)
  if (!response.ok) {
    throw new ApiResponseError(response.status, `Request to ${url} failed with status ${response.status}`)
  }
  return response.json()
}

export const httpApi: CountersignApi = {
  getMeta() {
    return requestJson('/api/meta')
  },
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
  listBatches() {
    return requestJson('/api/batches')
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
  subscribePayout(id, onEvent, handlers = {}) {
    const stream = new EventSource(`/api/payouts/${encodeURIComponent(id)}/events`)
    const detach = () => {
      stream.onmessage = null
      stream.onerror = null
      stream.removeEventListener('end', end)
      stream.close()
    }
    // The server sends `event: end` before closing a finished stream; without it EventSource
    // would reconnect and replay the history again.
    const end = () => {
      detach()
      handlers.onEnd?.()
    }
    stream.onmessage = (event: MessageEvent<string>) => {
      const payoutEvent: PayoutEvent = JSON.parse(event.data)
      onEvent(payoutEvent)
    }
    stream.addEventListener('end', end)
    stream.onerror = () => {
      handlers.onError?.({ retrying: stream.readyState !== EventSource.CLOSED })
    }
    return detach
  },
  getPassport(id) {
    return requestJson(`/api/passports/${encodeURIComponent(id)}`)
  },
  passportCsvUrl(id) {
    return `/api/passports/${encodeURIComponent(id)}/csv`
  },
}
