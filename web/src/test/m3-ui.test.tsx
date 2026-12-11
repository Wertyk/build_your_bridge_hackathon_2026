import { act, render, renderHook, screen, waitFor, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import App from '@/App'
import type { CountersignApi } from '@/data/api'
import { fixturesApi } from '@/data/fixtures'
import { httpApi } from '@/data/http'
import type { PayoutEvent } from '@/data/types'
import { ApiContext } from '@/data/useApi'
import { useInvoiceVerdict } from '@/features/verdict/hooks/useInvoiceVerdict'
import recordedInvoices from '../../../tests/fixtures/api/invoices.json'
import recordedEvents from '../../../tests/fixtures/api/payout-events.json'

const payoutEvents = recordedEvents as PayoutEvent[]
const payoutId = payoutEvents[0].payoutId
const payoutPath = '/app/payouts/' + payoutId
const liveMeta: CountersignApi['getMeta'] = async () => ({ ...await fixturesApi.getMeta(), mode: 'live' })

function open(path: string, api: CountersignApi = fixturesApi) {
  window.history.replaceState(null, '', path)
  return render(<ApiContext.Provider value={api}><App /></ApiContext.Provider>)
}

afterEach(() => vi.unstubAllGlobals())

it('keeps a payout with a Gaian hash mismatch failed even when Gaian reports completion', async () => {
  const failed: PayoutEvent = {
    ...payoutEvents[9],
    step: 'failed',
    message: 'Gaian reported a different Stellar transaction hash.',
  }
  const getPayout = vi.fn(async () => ({
    ...await fixturesApi.getPayout(payoutId),
    state: 'failed' as const, outcome: 'failed' as const, paidAt: null,
  }))
  const listPassports = vi.fn(fixturesApi.listPassports)
  open(payoutPath, {
    ...fixturesApi, getPayout, getMeta: liveMeta, listPassports,
    subscribePayout(_id, onEvent) {
      onEvent(payoutEvents[8])
      onEvent(failed)
      return () => {}
    },
  })

  expect(await screen.findByText(failed.message!)).toBeVisible()
  expect(await screen.findByText('INV-2026-0412 · Tran Minh Quang · 2,450,000 VND · ceiling 100.00 USDC')).toBeVisible()
  expect(screen.getByText('Payout failed')).toBeVisible()
  expect(screen.queryByRole('heading', { name: 'Paid' })).not.toBeInTheDocument()
  expect(screen.queryByText(/Gaian reports .* paid/)).not.toBeInTheDocument()
  expect(screen.queryByRole('link', { name: 'Open payment passport' })).not.toBeInTheDocument()
  expect(within(screen.getByRole('region', { name: 'Settlement statuses' })).getByText('Completed')).toBeVisible()
  expect(listPassports).not.toHaveBeenCalled()
})

it('uses a completed live summary even before the stream delivers the completion event', async () => {
  open(payoutPath, {
    ...fixturesApi, getMeta: liveMeta,
    subscribePayout: () => () => {},
    getPayout: async () => ({ ...await fixturesApi.getPayout(payoutId), state: 'completed', outcome: null }),
  })
  expect(await screen.findByRole('heading', { name: 'Paid', level: 2 })).toBeVisible()
  expect(screen.getByRole('link', { name: 'Open payment passport' })).toBeVisible()
})

it('waits for reported statuses, shows transport retry, then renders the event statuses', async () => {
  let receive!: Parameters<CountersignApi['subscribePayout']>[1]
  let stream!: NonNullable<Parameters<CountersignApi['subscribePayout']>[2]>
  open(payoutPath, {
    ...fixturesApi,
    subscribePayout(_id, callback, handlers) {
      receive = callback
      stream = handlers!
      return () => {}
    },
  })
  expect(screen.getByText('Waiting for the first status')).toBeVisible()
  expect(screen.queryByText('Not submitted')).not.toBeInTheDocument()
  expect(screen.queryByText('Not started')).not.toBeInTheDocument()

  act(() => stream.onError?.({ retrying: true }))
  expect(await screen.findByText('Status unavailable. Retrying…')).toBeVisible()
  expect(screen.queryByText('Not submitted')).not.toBeInTheDocument()
  expect(screen.queryByText('Not started')).not.toBeInTheDocument()

  act(() => receive(payoutEvents[0]))
  const card = within(screen.getByRole('region', { name: 'Settlement statuses' }))
  expect(card.getByText('Not submitted')).toBeVisible()
  expect(card.getByText('Not started')).toBeVisible()
  expect(screen.queryByText('Status unavailable. Retrying…')).not.toBeInTheDocument()
})

it.each(['route', 'inbox panel'])('renders HTTP 404 as Invoice not found on the %s', async (surface) => {
  const id = 'missing-invoice'
  const fetchInvoice = vi.fn(async () => Response.json({ detail: 'Invoice not found' }, { status: 404 }))
  vi.stubGlobal('fetch', fetchInvoice)
  const api = {
    ...fixturesApi, getInvoice: httpApi.getInvoice,
    // The list can still contain an invoice whose detail was removed.
    listInvoices: async () => [{ ...await fixturesApi.getInvoice('new_payee'), id }],
  }
  open(surface === 'route' ? '/app/invoices/' + id : '/app/?invoice=' + id, api)

  const heading = await screen.findByRole('heading', { name: 'Invoice not found' })
  expect(heading).toBeVisible()
  expect(heading.querySelector('svg')).toHaveAttribute('aria-hidden', 'true')
  const feedback = within(heading.closest('section')!)
  expect(feedback.getByText('The link may be wrong or the invoice was removed.')).toBeVisible()
  expect(feedback.getByRole('link', { name: 'Back to the Inbox' })).toHaveAttribute('href', '/app/')
  expect(feedback.queryByRole('button', { name: 'Try again' })).not.toBeInTheDocument()
  expect(fetchInvoice).toHaveBeenCalledExactlyOnceWith('/api/invoices/' + id, undefined)
})

it.each(['network', 'server'])('keeps Try again after a %s error', async (failure) => {
  vi.stubGlobal('fetch', vi.fn(async () => {
    if (failure === 'network') throw new TypeError('Network error')
    return Response.json({ detail: 'Server error' }, { status: 500 })
  }))
  open('/app/invoices/match', { ...fixturesApi, getInvoice: httpApi.getInvoice })
  expect(await screen.findByRole('alert')).toHaveTextContent('The verification result for this invoice could not be loaded.')
  expect(screen.getByRole('button', { name: 'Try again' })).toBeVisible()
  expect(screen.queryByRole('heading', { name: 'Invoice not found' })).not.toBeInTheDocument()
})

it('shows the contract fixture in the preview and labels the specimen data', () => {
  const invoice = recordedInvoices.find(({ id }) => id === 'details_changed')!
  open('/preview')
  const verdict = within(screen.getByRole('region', { name: 'Verification of ' + invoice.invoiceNumber }))
  expect(verdict.getByRole('heading', { name: 'Blocked' })).toBeVisible()
  expect(verdict.getByText('The bank says this account belongs to ' + invoice.vop.bankName + '.')).toBeVisible()
  expect(verdict.getByText(invoice.vop.invoiceName)).toBeVisible()
  expect(verdict.getByText(invoice.qr.bankBin + ' ' + invoice.qr.account)).toBeVisible()
  expect(verdict.getByText('3,920,000 VND')).toBeVisible()
  expect(verdict.getByText('Ignored')).toBeVisible()
  const sample = within(screen.getByRole('region', { name: 'Sample data' }))
  expect(sample.getByRole('table')).toBeVisible()
  expect(sample.getByText('Supplier payouts this week')).toBeVisible()
})

it('classifies a GET invoice 404 separately in the verdict hook', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => Response.json({ detail: 'Invoice not found' }, { status: 404 })))
  const api = { ...fixturesApi, getInvoice: httpApi.getInvoice }
  const { result } = renderHook(() => useInvoiceVerdict('missing'), {
    wrapper: ({ children }) => <ApiContext.Provider value={api}>{children}</ApiContext.Provider>,
  })
  await waitFor(() => expect(result.current).toMatchObject({ status: 'not-found' }))
})
