import { afterEach, describe, expect, it, vi } from 'vitest'
import { httpApi } from '@/data/http'
import type { PayoutEvent } from '@/data/types'

afterEach(() => {
  sessionStorage.clear()
  localStorage.clear()
  vi.unstubAllGlobals()
})

describe('httpApi', () => {
  it('adds the operator token to writes but leaves public reads unauthenticated and builds multipart invoice data', async () => {
    const fetchMock = vi.fn((_url: string, _options?: RequestInit) => Promise.resolve(Response.json({ id: 'record' })))
    vi.stubGlobal('fetch', fetchMock)
    httpApi.setOperatorToken('test-operator')
    const file = new File(['mock'], 'invoice.png', { type: 'image/png' })

    await httpApi.listInvoices()
    await httpApi.uploadInvoice({ file, supplierName: 'Supplier', invoiceNumber: 'INV-1' })
    await httpApi.createBatch(['record'])
    await httpApi.approveBatch('record')
    await httpApi.startPayout('record', 'payout-key')

    const requests = fetchMock.mock.calls
    expect(requests.map(([, options]) => new Headers(options?.headers).get('Authorization')))
      .toEqual([null, 'Bearer test-operator', 'Bearer test-operator', 'Bearer test-operator', 'Bearer test-operator'])
    expect(requests[1][0]).toBe('/api/invoices')
    const multipart = requests[1][1]?.body as FormData
    expect(multipart.get('file')).toBe(file)
    expect(multipart.get('supplierName')).toBe('Supplier')
    expect(multipart.get('invoiceNumber')).toBe('INV-1')
    expect(new Headers(requests[1][1]?.headers).has('Content-Type')).toBe(false)
    expect(sessionStorage.getItem('countersign.operator-token')).toBe('test-operator')
    expect(localStorage.length).toBe(0)
  })

  it('verifies a candidate through GET /api/operator without replacing an active token on 401', async () => {
    httpApi.setOperatorToken('previous-test-operator')
    const request = vi.fn()
      .mockResolvedValueOnce(Response.json({ name: 'Alice' }))
      .mockResolvedValueOnce(Response.json({ detail: 'invalid' }, { status: 401 }))
    vi.stubGlobal('fetch', request)
    await expect(httpApi.getOperator()).resolves.toEqual({ name: 'Alice' })
    await expect(httpApi.getOperator('rejected-test-operator')).rejects.toMatchObject({ status: 401 })
    expect(request.mock.calls.map(([url, options]) => [url, options.method, options.headers.get('Authorization')])).toEqual([
      ['/api/operator', undefined, 'Bearer previous-test-operator'],
      ['/api/operator', undefined, 'Bearer rejected-test-operator'],
    ])
    expect(sessionStorage.getItem('countersign.operator-token')).toBe('previous-test-operator')
  })

  it('clears a rejected token and throws an ApiResponseError with status 401', async () => {
    httpApi.setOperatorToken('expired-test-operator')
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json({ detail: 'invalid' }, { status: 401 })))

    await expect(httpApi.approveBatch('batch')).rejects.toMatchObject({ status: 401 })
    expect(httpApi.hasOperatorToken()).toBe(false)
    expect(sessionStorage.getItem('countersign.operator-token')).toBeNull()
  })

  it('keeps a replacement token when the previous operator request returns a late 401', async () => {
    let respond!: (response: Response) => void
    vi.stubGlobal('fetch', vi.fn(() => new Promise<Response>((resolve) => { respond = resolve })))
    httpApi.setOperatorToken('previous-test-operator')
    const approval = httpApi.approveBatch('batch')
    httpApi.setOperatorToken('replacement-test-operator')
    respond(new Response(null, { status: 401 }))

    await expect(approval).rejects.toMatchObject({ status: 401 })
    expect(sessionStorage.getItem('countersign.operator-token')).toBe('replacement-test-operator')
  })
  it.each([
    ['/api/meta', () => httpApi.getMeta(), { mode: 'live', network: 'testnet', recordedAt: null, recording: null }],
    ['/api/batches', () => httpApi.listBatches(), []],
    ['/api/passports', () => httpApi.listPassports(), []],
    ['/api/payouts/p%2F1', () => httpApi.getPayout('p/1'), { id: 'p/1' }],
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

    await expect(httpApi.approveBatch('batch')).rejects.toMatchObject({ status: 409, message: 'Conflict' })
  })

  it('builds a CSV download URL without initiating a request', () => {
    const fetchMock = vi.fn()
    vi.stubGlobal('fetch', fetchMock)

    expect(httpApi.passportCsvUrl('p 1')).toBe('/api/passports/p%201/csv')
    expect(fetchMock).not.toHaveBeenCalled()
  })

  function stubEventSource() {
    const listeners = new Map<string, () => void>()
    const stream = {
      readyState: 1,
      onmessage: null as ((event: MessageEvent<string>) => void) | null,
      onerror: null as (() => void) | null,
      close: vi.fn(),
      addEventListener: vi.fn((type: string, listener: () => void) => listeners.set(type, listener)),
      removeEventListener: vi.fn((type: string) => listeners.delete(type)),
      emit: (type: string) => listeners.get(type)?.(),
    }
    const eventSource = Object.assign(
      vi.fn(function () {
        return stream
      }),
      { CONNECTING: 0, OPEN: 1, CLOSED: 2 },
    )
    vi.stubGlobal('EventSource', eventSource)
    return { stream, eventSource }
  }

  it('ends the subscription when the server sends the end event', () => {
    const { stream } = stubEventSource()
    const onEnd = vi.fn()

    httpApi.subscribePayout('p1', vi.fn(), { onEnd })
    stream.emit('end')

    expect(onEnd).toHaveBeenCalledOnce()
    expect(stream.close).toHaveBeenCalledOnce()
    expect(stream.onmessage).toBeNull()
    expect(stream.removeEventListener).toHaveBeenCalledWith('end', expect.any(Function))
  })

  it('reports whether the transport is retrying after an error', () => {
    const { stream } = stubEventSource()
    const onError = vi.fn()

    httpApi.subscribePayout('p1', vi.fn(), { onError })
    stream.readyState = 0
    stream.onerror?.()
    stream.readyState = 2
    stream.onerror?.()

    expect(onError.mock.calls).toEqual([[{ retrying: true }], [{ retrying: false }]])
  })

  it('delivers SSE messages and closes the stream on unsubscribe', () => {
    const { stream, eventSource } = stubEventSource()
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
