import { afterEach, describe, expect, it, vi } from 'vitest'
import { httpApi } from '@/data/http'
import type { PayoutEvent } from '@/data/types'

afterEach(() => vi.unstubAllGlobals())

describe('httpApi', () => {
  it.each([
    ['/api/invoices', () => httpApi.listInvoices(), []],
    ['/api/invoices/inv%2F1', () => httpApi.getInvoice('inv/1'), { id: 'inv/1' }],
    ['/api/passports/p%201', () => httpApi.getPassport('p 1'), { id: 'p 1' }],
  ] as const)('reads JSON from %s', async (url, read, body) => {
    const fetchMock = vi.fn().mockResolvedValue(Response.json(body))
    vi.stubGlobal('fetch', fetchMock)

    await expect(read()).resolves.toEqual(body)
    expect(fetchMock).toHaveBeenCalledWith(url, undefined)
  })

  it('posts approvals and passes the payout idempotency key through', async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(Response.json({ id: 'batch' }))
      .mockResolvedValueOnce(Response.json({ id: 'payout' }))
    vi.stubGlobal('fetch', fetchMock)

    await expect(httpApi.approveBatch('batch')).resolves.toEqual({ id: 'batch' })
    await expect(httpApi.startPayout('batch', 'attempt-1')).resolves.toEqual({ id: 'payout' })
    expect(fetchMock).toHaveBeenNthCalledWith(1, '/api/batches/batch/approve', {
      method: 'POST',
    })
    expect(fetchMock).toHaveBeenNthCalledWith(2, '/api/batches/batch/payout', {
      method: 'POST',
      headers: { 'X-Idempotency-Key': 'attempt-1' },
    })
  })

  it('creates a batch from invoice IDs and reads it back', async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(Response.json({ id: 'batch' }))
      .mockResolvedValueOnce(Response.json({ id: 'batch' }))
    vi.stubGlobal('fetch', fetchMock)

    await expect(httpApi.createBatch(['match', 'new_payee'])).resolves.toEqual({ id: 'batch' })
    await expect(httpApi.getBatch('batch/1')).resolves.toEqual({ id: 'batch' })
    expect(fetchMock).toHaveBeenNthCalledWith(1, '/api/batches', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ invoiceIds: ['match', 'new_payee'] }),
    })
    expect(fetchMock).toHaveBeenNthCalledWith(2, '/api/batches/batch%2F1', undefined)
  })

  it('rejects an unsuccessful response', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json({ detail: 'Conflict' }, {
      status: 409,
    })))

    await expect(httpApi.approveBatch('batch')).rejects.toThrow('409')
  })

  it('builds a CSV download URL without initiating a request', () => {
    const fetchMock = vi.fn()
    vi.stubGlobal('fetch', fetchMock)

    expect(httpApi.passportCsvUrl('p 1')).toBe('/api/passports/p%201/csv')
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('delivers SSE messages and closes the stream on unsubscribe', () => {
    const stream = {
      onmessage: null as ((event: MessageEvent<string>) => void) | null,
      close: vi.fn(),
    }
    const eventSource = vi.fn(function () {
      return stream
    })
    vi.stubGlobal('EventSource', eventSource)
    const onEvent = vi.fn()
    // Shape check only: transport test values, not recorded data.
    const payoutEvent: PayoutEvent = {
      payoutId: 'p/1',
      step: 'submitted',
      at: '2026-12-10T12:00:00Z',
      stellarStatus: 'confirmed',
      gaianStatus: 'awaiting_deposit',
      txHash: null,
      orderId: null,
      message: null,
      xdrChecks: null,
    }

    const unsubscribe = httpApi.subscribePayout('p/1', onEvent)
    expect(eventSource).toHaveBeenCalledWith('/api/payouts/p%2F1/events')
    stream.onmessage?.(new MessageEvent('message', { data: JSON.stringify(payoutEvent) }))
    expect(onEvent).toHaveBeenCalledExactlyOnceWith(payoutEvent)

    unsubscribe()
    expect(stream.close).toHaveBeenCalledOnce()
    expect(stream.onmessage).toBeNull()
  })
})
