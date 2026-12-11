import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import App from '@/App'
import type { CountersignApi } from '@/data/api'
import { fixturesApi } from '@/data/fixtures'
import { httpApi } from '@/data/http'
import { ApiContext } from '@/data/useApi'

function renderInbox(api: CountersignApi) {
  return render(<ApiContext.Provider value={api}><App /></ApiContext.Provider>)
}

const liveApi: CountersignApi = {
  ...fixturesApi,
  setOperatorToken: httpApi.setOperatorToken,
  hasOperatorToken: httpApi.hasOperatorToken,
  getOperator: async () => ({ name: 'Treasurer' }),
  listInvoices: async () => (await fixturesApi.listInvoices()).map((invoice) => invoice.id === 'match'
    ? { ...invoice, status: 'open', batchId: null, payoutId: null } : invoice),
  async getMeta() {
    return { mode: 'live', network: 'testnet', recordedAt: null, recording: null }
  },
}

const openButton = () => screen.getByRole('button', { name: 'Approve batch' })
const matchCheckbox = () => screen.findByRole('checkbox', { name: 'Include INV-2026-0412 in batch' })

async function openBatch(api: CountersignApi) {
  renderInbox(api)
  fireEvent.click(await matchCheckbox())
  await waitFor(() => expect(openButton()).toBeEnabled())
  fireEvent.click(openButton())
  return within(await screen.findByRole('dialog', { name: 'Approve batch' }))
}

beforeEach(() => {
  sessionStorage.setItem('countersign.operator-token', 'test-operator')
  window.history.replaceState(null, '', '/app/')
})

afterEach(() => {
  sessionStorage.clear()
  vi.useRealTimers()
})

describe('Batch approval at /app/', () => {
  it('keeps Inbox current while batch approval is open', async () => {
    const user = userEvent.setup()
    renderInbox(liveApi)
    const nav = screen.getByRole('navigation', { name: 'Main navigation' })
    const active = () => nav.querySelector('[aria-current="page"]')
    expect(active()).toHaveTextContent('Inbox')

    await user.click(await matchCheckbox())
    await user.click(openButton())
    const dialog = within(await screen.findByRole('dialog', { name: 'Approve batch' }))
    expect(active()).toHaveTextContent('Inbox')

    await user.click(dialog.getByRole('button', { name: 'Cancel' }))
    expect(active()).toHaveTextContent('Inbox')
  })

  it('only submits selected eligible invoices and keeps verdict selection independent', async () => {
    const createBatch = vi.fn(fixturesApi.createBatch)
    const user = userEvent.setup()
    renderInbox({ ...liveApi, createBatch })

    await user.click(await screen.findByRole('button', { name: 'Blocked 1' }))
    const blockedRow = screen.getByRole('row', { name: /Details changed/ })
    const blocked = within(blockedRow).getByRole('checkbox')
    expect(blocked).toBeDisabled()
    await user.click(blocked)
    await user.click(screen.getByRole('button', { name: 'To review 2' }))
    expect(openButton()).toBeDisabled()

    const checkbox = await matchCheckbox()
    const newPayee = screen.getByRole('button', { name: 'Review invoice INV-2026-0418' })
    await user.click(newPayee)
    await user.click(checkbox)
    expect(checkbox).toBeChecked()
    expect(newPayee).toHaveAttribute('aria-current', 'true')
    await user.click(openButton())

    const dialog = within(await screen.findByRole('dialog', { name: 'Approve batch' }))
    expect(createBatch).toHaveBeenCalledExactlyOnceWith(['match'])
    expect(await dialog.findByText('INV-2026-0412')).toBeInTheDocument()
    expect(dialog.getByText('Tran Minh Quang')).toBeInTheDocument()
    expect(dialog.getAllByText('2,450,000 VND')).toHaveLength(2)
    expect(dialog.getByText('0 of 1')).toBeInTheDocument()
    expect(dialog.getByText('100.00 USDC')).toBeInTheDocument()
    expect(dialog.getByText('95.84 USDC')).toBeInTheDocument()
  })

  it('counts down from the recorded deadline and explains an expired quote', async () => {
    const batch = await fixturesApi.getBatch('batch-match')
    const expiresAt = Date.parse(batch.quote!.expiresAt)
    vi.useFakeTimers({ toFake: ['Date', 'setTimeout', 'clearTimeout'] })
    vi.setSystemTime(expiresAt - 120_000)

    renderInbox(liveApi)
    await act(async () => {})
    fireEvent.click(screen.getByRole('checkbox', { name: 'Include INV-2026-0412 in batch' }))
    await act(async () => fireEvent.click(openButton()))
    const dialog = within(screen.getByRole('dialog'))

    expect(dialog.getByText('2:00')).toBeInTheDocument()
    expect(dialog.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '120')
    expect(dialog.getByRole('progressbar')).toHaveAttribute('aria-valuetext', '2:00 remaining')
    expect(dialog.getByRole('progressbar')).toHaveAccessibleDescription('2:00 remaining')
    act(() => vi.advanceTimersByTime(1_000))
    expect(dialog.getByText('1:59')).toBeInTheDocument()
    expect(dialog.getByRole('progressbar')).toHaveAttribute('aria-valuetext', '1:59 remaining')
    act(() => vi.advanceTimersByTime(59_000))
    expect(dialog.getByText('60 seconds remaining for this quote.')).toHaveAttribute('role', 'status')
    act(() => vi.advanceTimersByTime(30_000))
    expect(dialog.getByText('30 seconds remaining for this quote.')).toHaveAttribute('role', 'status')
    act(() => vi.advanceTimersByTime(30_000))
    expect(dialog.getByText(/Quote expired.*fresh quote is taken after the vault is funded/)).toBeInTheDocument()
    expect(dialog.queryByRole('alert')).toBeNull()
    expect(dialog.getByRole('button', { name: /^Approve as .* · up to / })).toBeEnabled()
  })

  it('requires reapproval if a refreshed quote exceeds the exact USDC ceiling', async () => {
    const batch = await fixturesApi.getBatch('batch-match')
    const approveBatch = vi.fn<CountersignApi['approveBatch']>().mockResolvedValue({
      ...batch,
      quote: { ...batch.quote!, usdcAmount: '100.0000001' },
    })
    const dialog = await openBatch({ ...liveApi, approveBatch })

    await userEvent.click(await dialog.findByRole('button', { name: /^Approve as .* · up to / }))
    expect(await dialog.findByRole('alert')).toHaveTextContent(
      'The quote is above the approved ceiling. The batch goes back for approval.',
    )
    expect(dialog.getAllByText('100.00 USDC')).toHaveLength(2)
    expect(dialog.getByRole('button', { name: /^Approve as .* · up to / })).toBeDisabled()
    expect(approveBatch).toHaveBeenCalledOnce()
  })

  it('blocks approval when the batch opens above the ceiling', async () => {
    const batch = await fixturesApi.getBatch('batch-match')
    const createBatch = vi.fn<CountersignApi['createBatch']>().mockResolvedValue({
      ...batch,
      quote: { ...batch.quote!, usdcAmount: '101.0000000' },
    })
    const approveBatch = vi.fn(fixturesApi.approveBatch)
    const dialog = await openBatch({ ...liveApi, createBatch, approveBatch })

    expect(await dialog.findByRole('alert')).toHaveTextContent('goes back for approval')
    const approve = dialog.getByRole('button', { name: /^Approve as .* · up to / })
    expect(approve).toBeDisabled()
    fireEvent.click(approve)
    expect(approveBatch).not.toHaveBeenCalled()
  })

  it('ignores repeated submits while pending and renders the returned countersignature', async () => {
    const batch = await fixturesApi.getBatch('batch-match')
    const at = batch.quote!.expiresAt
    let finish!: (value: typeof batch) => void
    const approveBatch = vi.fn<CountersignApi['approveBatch']>(
      () => new Promise((resolve) => { finish = resolve }),
    )
    const dialog = await openBatch({ ...liveApi, approveBatch })

    const approve = await dialog.findByRole('button', { name: /^Approve as .* · up to / })
    act(() => {
      approve.click()
      approve.click()
    })
    expect(approveBatch).toHaveBeenCalledExactlyOnceWith(batch.id)
    expect(dialog.getByText('Recording approval…')).toHaveAttribute('role', 'status')
    expect(approve).toBeDisabled()

    await act(async () => finish({ ...batch, status: 'approved', approvals: [{ approver: 'Treasurer', at, source: 'countersign', kind: 'batch', ceilingUsdc: batch.ceilingUsdc }] }))
    expect(dialog.getByText('1 of 1')).toBeInTheDocument()
    expect(dialog.getByText('Treasurer')).toBeInTheDocument()
    expect(dialog.getByText(/Dec 2026.*UTC/)).toHaveAttribute('datetime', at)
    expect(dialog.getByText(/You approved at .* Batch approved/)).toHaveAttribute('role', 'status')
  })

  it('shows a friendly approval error and lets the user retry the same batch', async () => {
    const batch = await fixturesApi.getBatch('batch-match')
    const approveBatch = vi.fn<CountersignApi['approveBatch']>()
      .mockRejectedValueOnce(new Error('raw response body'))
      .mockResolvedValueOnce({
        ...batch,
        status: 'approved',
        approvals: [{ approver: 'Treasurer', at: batch.quote!.expiresAt, source: 'countersign', kind: 'batch', ceilingUsdc: batch.ceilingUsdc }],
      })
    const dialog = await openBatch({ ...liveApi, approveBatch })
    const user = userEvent.setup()
    await user.click(await dialog.findByRole('button', { name: /^Approve as .* · up to / }))

    expect(await dialog.findByRole('alert')).toHaveTextContent('We could not record your approval.')
    expect(dialog.queryByText('raw response body')).toBeNull()
    await user.click(dialog.getByRole('button', { name: 'Try again' }))
    expect(await dialog.findByText('1 of 1')).toBeInTheDocument()
    expect(approveBatch.mock.calls).toEqual([[batch.id], [batch.id]])
  })

  it.each(['CLOSE', 'NEW_PAYEE'] as const)(
    'uses the returned two-person quorum for %s and waits for the second signature',
    async (outcome) => {
      const batch = await fixturesApi.getBatch('batch-match')
      const at = batch.quote!.expiresAt
      const multi = { ...batch, requiredApprovals: 2, invoiceIds: ['match', 'new_payee'] }
      const listInvoices = async () => (await liveApi.listInvoices()).map((invoice) => (
        invoice.id === 'new_payee' ? { ...invoice, vop: { ...invoice.vop, outcome } } : invoice
      ))
      const createBatch = vi.fn<CountersignApi['createBatch']>().mockResolvedValue(multi)
      const approveBatch = vi.fn<CountersignApi['approveBatch']>().mockResolvedValue({
        ...multi, approvals: [{ approver: 'Treasurer', at, source: 'countersign', kind: 'batch', ceilingUsdc: multi.ceilingUsdc }],
      })
      renderInbox({ ...liveApi, listInvoices, createBatch, approveBatch })
      const user = userEvent.setup()
      await user.click(await matchCheckbox())
      await user.click(await screen.findByRole('checkbox', { name: 'Include INV-2026-0418 in batch' }))
      await user.click(openButton())

      expect(createBatch).toHaveBeenCalledExactlyOnceWith(['match', 'new_payee'])
      const dialog = within(await screen.findByRole('dialog', { name: 'Approve batch' }))
      expect(await dialog.findByText('0 of 2')).toBeInTheDocument()
      expect(dialog.getByText('INV-2026-0412')).toBeInTheDocument()
      expect(dialog.getByText('INV-2026-0418')).toBeInTheDocument()
      await user.click(dialog.getByRole('button', { name: /^Approve as .* · up to / }))
      expect(await dialog.findByText('1 of 2')).toBeInTheDocument()
      expect(dialog.getByText(/You approved at .* The next approval must come from another operator/)).toHaveAttribute('role', 'status')
      expect(dialog.getByText('Waiting for another operator. After the second approval and vault funding, Countersign takes a fresh quote and checks it against this ceiling.')).toBeVisible()
      expect(dialog.queryByRole('progressbar')).not.toBeInTheDocument()
      expect(approveBatch).toHaveBeenCalledOnce()
    },
  )

  it('shows named loading and allows recovery from a creation error', async () => {
    const batch = await fixturesApi.getBatch('batch-match')
    let fail!: (error: Error) => void
    const createBatch = vi.fn<CountersignApi['createBatch']>()
      .mockImplementationOnce(() => new Promise((_, reject) => { fail = reject }))
      .mockResolvedValueOnce(batch)
    const dialog = await openBatch({ ...liveApi, createBatch })

    expect(dialog.getByText('Preparing batch…').closest('[role=status]')).toBeInTheDocument()
    await act(async () => fail(new Error('raw response body')))
    expect(dialog.getByRole('alert')).toHaveTextContent('We could not create the batch.')
    await userEvent.click(dialog.getByRole('button', { name: 'Try again' }))
    expect(await dialog.findByText('0 of 1')).toBeInTheDocument()
    expect(createBatch.mock.calls).toEqual([[['match']], [['match']]])
  })

  it('labels replay and hides operator and monetary controls even with a stored token', async () => {
    renderInbox(fixturesApi)
    expect(await screen.findByText(/read-only\. Live payouts need an operator/)).toBeVisible()
    expect(await screen.findByRole('checkbox', { name: 'Include INV-2026-0418 in batch' })).toBeDisabled()
    for (const name of ['Approve batch', 'Operator sign-in', 'Upload invoice', 'Start payout']) {
      expect(screen.queryByRole('button', { name })).not.toBeInTheDocument()
    }
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })
})
