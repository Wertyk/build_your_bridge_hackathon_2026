import { act, render, renderHook, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { PropsWithChildren } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import App from '@/App'
import type { CountersignApi } from '@/data/api'
import { fixturesApi } from '@/data/fixtures'
import { ApiContext } from '@/data/useApi'
import { useInbox } from '@/features/inbox/hooks/useInbox'

function withApi(api: CountersignApi) {
  return function Wrapper({ children }: PropsWithChildren) {
    return <ApiContext.Provider value={api}>{children}</ApiContext.Provider>
  }
}

function renderInbox(api = fixturesApi) {
  return render(<App />, { wrapper: withApi(api) })
}

beforeEach(() => {
  window.history.replaceState(null, '', '/app/')
})

describe('useInbox', () => {
  it('counts all recorded invoices and defaults to the first reviewable invoice', async () => {
    const { result } = renderHook(useInbox, { wrapper: withApi(fixturesApi) })

    expect(result.current.status).toBe('loading')
    await waitFor(() => {
      expect(result.current).toMatchObject({ status: 'ready', selectedId: 'new_payee', filter: 'review' })
    })
    if (result.current.status !== 'ready') throw new Error('Inbox did not load')
    expect(result.current.rows.map((row) => row.id)).toEqual(['new_payee'])
    expect(result.current.filters.map(({ count }) => count)).toEqual([1, 0, 1, 1])
  })

  it('falls back to the first reviewable invoice when the URL is unknown', async () => {
    window.history.replaceState(null, '', '/app/?invoice=unknown')
    const listInvoices = async () => (await fixturesApi.listInvoices()).filter((invoice) => !invoice.vop.blocked)
    const { result } = renderHook(useInbox, { wrapper: withApi({ ...fixturesApi, listInvoices }) })

    await waitFor(() => {
      expect(result.current).toMatchObject({ status: 'ready', selectedId: 'new_payee' })
    })
  })

  it('opens the first non-empty filter when nothing is left to review', async () => {
    const listInvoices = async () => (await fixturesApi.listInvoices()).filter((invoice) => invoice.status !== 'open' && invoice.status !== 'in_batch')
    const { result } = renderHook(useInbox, { wrapper: withApi({ ...fixturesApi, listInvoices }) })

    await waitFor(() => {
      expect(result.current).toMatchObject({ status: 'ready', filter: 'paid', selectedId: 'match' })
    })
    if (result.current.status !== 'ready') throw new Error('Inbox did not load')
    expect(result.current.filters.map(({ count }) => count)).toEqual([0, 0, 1, 1])
  })

  it('honors deep links and updates the selection on browser navigation', async () => {
    window.history.replaceState(null, '', '/app/?invoice=new_payee')
    const { result } = renderHook(useInbox, { wrapper: withApi(fixturesApi) })

    await waitFor(() => {
      expect(result.current).toMatchObject({ status: 'ready', selectedId: 'new_payee' })
    })
    act(() => {
      window.history.replaceState(null, '', '/app/?invoice=match')
      window.dispatchEvent(new PopStateEvent('popstate'))
    })
    expect(result.current).toMatchObject({ status: 'ready', selectedId: 'match' })
  })
})

describe('Inbox at /app/', () => {
  it('keeps Inbox current on the standalone invoice page', async () => {
    window.history.replaceState(null, '', '/app/invoices/details_changed')
    renderInbox()

    expect(await screen.findByRole('heading', { name: 'Blocked' })).toBeVisible()
    expect(within(screen.getByRole('navigation', { name: 'Main navigation' })).getByRole('link', { name: 'Inbox' })).toHaveAttribute('aria-current', 'page')
  })

  it('shows recorded amounts, check badges and approval requirements', async () => {
    renderInbox()

    expect(screen.getByRole('heading', { name: 'Inbox' })).toBeInTheDocument()
    const table = within(await screen.findByRole('table', { name: 'Invoices' }))
    const filters = within(await screen.findByRole('group', { name: 'Invoice status' }))
    expect(table.getByRole('columnheader', { name: 'Amount (VND)' })).toBeVisible()
    const expected = [
      ['To review 1', 'Tran Minh Quang Design Studio', '1,180,000 VND', 'New payee', 'Needs 2 approvals'],
      ['Paid 1', 'Tran Minh Quang', '2,450,000 VND', 'Match', 'Paid 10 Dec'],
      ['Blocked 1', 'Saigon Precision Parts Co., Ltd', '3,920,000 VND', 'Details changed', 'Blocked'],
    ]
    for (const [filter, supplier, amount, outcome, approvals] of expected) {
      const segment = filters.getByRole('button', { name: filter })
      if (segment.getAttribute('aria-pressed') !== 'true') await userEvent.click(segment)
      const row = within(table.getAllByRole('row')[1])
      expect(row.getByTitle(supplier)).toHaveTextContent(supplier)
      expect(row.getByRole('cell', { name: amount })).toHaveClass('tabular-nums')
      expect(row.getByText(outcome).querySelector('svg')).toHaveAttribute('aria-hidden', 'true')
      expect(row.getByText(approvals)).toBeInTheDocument()
    }

    expect(await screen.findByRole('heading', { name: 'Blocked' })).toBeInTheDocument()
    expect(screen.getByText('The bank says this account belongs to TRAN MINH QUANG.')).toBeInTheDocument()
    expect(within(screen.getByRole('navigation', { name: 'Main navigation' })).getByRole('link', { name: 'Inbox' })).toHaveAttribute('aria-current', 'page')
    expect(screen.getByRole('link', { name: 'Batches' })).toHaveAttribute('href', '/app/batches')
    expect(screen.getByRole('link', { name: 'Passports' })).toHaveAttribute('href', '/app/passports')
  })

  it('sets the selected invoice in the URL from a row click or Enter', async () => {
    window.history.replaceState(null, '', '/app/?mode=demo#inbox')
    const user = userEvent.setup()
    renderInbox()

    await user.click(await screen.findByRole('button', { name: 'Paid 1' }))
    const match = await screen.findByRole('row', { name: /INV-2026-0412/ })
    await user.click(within(match).getByTitle('Tran Minh Quang'))
    expect(window.location.search).toBe('?mode=demo&invoice=match')
    expect(window.location.hash).toBe('#inbox')
    expect(await screen.findByText('The bank confirms this account belongs to TRAN MINH QUANG.')).toBeInTheDocument()
    expect(within(match).getByRole('button')).toHaveAttribute('aria-current', 'true')

    await user.click(screen.getByRole('button', { name: 'To review 1' }))
    const newPayee = screen.getByRole('button', { name: /INV-2026-0418/ })
    newPayee.focus()
    await user.keyboard('{Enter}')
    expect(window.location.search).toBe('?mode=demo&invoice=new_payee')
    expect(newPayee).toHaveAttribute('aria-current', 'true')
    expect(await screen.findByRole('region', { name: 'Verification of INV-2026-0418' })).toHaveTextContent('Needs 2 approvals')
  })

  it('shows loading skeletons while waiting for the list', () => {
    const listInvoices = vi.fn<CountersignApi['listInvoices']>(() => new Promise(() => {}))
    const { container } = renderInbox({ ...fixturesApi, listInvoices, getMeta: async () => ({ ...(await fixturesApi.getMeta()), mode: 'live' }) })

    expect(screen.getByText('Loading invoices…')).toBeInTheDocument()
    expect(container.querySelectorAll('[data-slot="skeleton"]').length).toBeGreaterThan(0)
    expect(listInvoices).toHaveBeenCalledOnce()
  })

  it('shows an empty state without opening a verdict', async () => {
    const getInvoice = vi.fn(fixturesApi.getInvoice)
    renderInbox({ ...fixturesApi, listInvoices: async () => [], getInvoice })

    expect(await screen.findByText('No invoices to review.')).toBeInTheDocument()
    expect(getInvoice).not.toHaveBeenCalled()
  })

  it('reports a list error and lets the user retry', async () => {
    const listInvoices = vi.fn<CountersignApi['listInvoices']>()
      .mockRejectedValueOnce(new Error('offline'))
      .mockImplementationOnce(fixturesApi.listInvoices)
    renderInbox({ ...fixturesApi, listInvoices, getMeta: async () => ({ ...(await fixturesApi.getMeta()), mode: 'live' }) })

    expect(await screen.findByRole('alert')).toHaveTextContent('could not load invoices')
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByRole('table', { name: 'Invoices' })).toBeInTheDocument()
    expect(listInvoices).toHaveBeenCalledTimes(2)
  })
})
