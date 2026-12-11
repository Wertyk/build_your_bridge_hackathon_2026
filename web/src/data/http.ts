import { ApiResponseError, type CountersignApi } from './api'
import { getOperatorToken, hasOperatorToken, setOperatorToken } from './operator'
import type { PayoutDecision, PayoutDecisionRequest, PayoutEvent } from './types'

async function requestJson<T>(url: string, options?: RequestInit): Promise<T> {
  const token = getOperatorToken()
  if (token && options?.method === 'POST') {
    const headers = new Headers(options?.headers)
    headers.set('Authorization', `Bearer ${token}`)
    options = { ...options, headers }
  }
  const response = await fetch(url, options)
  if (!response.ok) {
    if (response.status === 401) {
      // A late response from the previous operator must not sign out their replacement.
      if (token && getOperatorToken() === token) setOperatorToken(null)
      throw new ApiResponseError(401, 'Sign in again with a valid operator token.')
    }

    const body: { detail?: unknown } | null = await response.json().catch(() => null)
    const detail = typeof body?.detail === 'string' ? body.detail : ''
    const message = (token ? detail.replaceAll(token, '[redacted]') : detail)
      || `Request to ${url} failed with status ${response.status}`
    throw new ApiResponseError(response.status, message)
  }
  return response.json()
}

function postDecision(id: string, decision: PayoutDecisionRequest): Promise<PayoutDecision> {
  return requestJson(`/api/payouts/${encodeURIComponent(id)}/decision`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(decision),
  })
}

export const httpApi: CountersignApi = {
  setOperatorToken,
  hasOperatorToken,
  async getOperator(candidate) {
    const token = candidate ?? getOperatorToken()
    const response = await fetch('/api/operator', { headers: new Headers(token ? { Authorization: `Bearer ${token}` } : {}) })
    if (!response.ok) throw new ApiResponseError(response.status, 'Could not verify the operator token.')
    return response.json()
  },
  getMeta() {
    return requestJson('/api/meta')
  },
  listSuppliers() {
    return requestJson('/api/suppliers')
  },
  listInvoices() {
    return requestJson('/api/invoices')
  },
  getInvoice(id) {
    return requestJson(`/api/invoices/${encodeURIComponent(id)}`)
  },
  uploadInvoice({ file, supplierName, invoiceNumber }) {
    const body = new FormData()
    body.set('file', file)
    if (supplierName) body.set('supplierName', supplierName)
    if (invoiceNumber) body.set('invoiceNumber', invoiceNumber)
    return requestJson('/api/invoices', { method: 'POST', body })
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
  reapprovePayout(id, quote) {
    return postDecision(id, { action: 'approve', ...quote })
  },
  cancelPayout(id, quote) {
    return postDecision(id, { action: 'cancel', ...quote })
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
  getPayout(id) {
    return requestJson(`/api/payouts/${encodeURIComponent(id)}`)
  },
  listPassports() {
    return requestJson('/api/passports')
  },
  getPassport(id) {
    return requestJson(`/api/passports/${encodeURIComponent(id)}`)
  },
  passportCsvUrl(id) {
    return `/api/passports/${encodeURIComponent(id)}/csv`
  },
}
