import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it, vi } from 'vitest'

import App from '@/App'
import { ApiResponseError, type CountersignApi } from '@/data/api'
import { httpApi } from '@/data/http'
import { fixturesApi } from '@/data/fixtures'
import { ApiContext } from '@/data/useApi'

const liveMeta = async () => ({ mode: 'live', network: 'testnet', recordedAt: null, recording: null } as const)

function open(path: string, api: CountersignApi = fixturesApi) {
  window.history.replaceState(null, '', path)
  render(<ApiContext.Provider value={api}><App /></ApiContext.Provider>)
}

it('shows lifecycle, a neutral viewed row and a disabled replay checkbox with its reason', async () => {
  open('/app/')
  const user = userEvent.setup()
  await user.click(await screen.findByRole('button', { name: 'Paid 1' }))
  expect((await screen.findAllByText('Paid 10 Dec'))[0]).toBeVisible()
  expect(screen.getByRole('checkbox', { name: /Include INV-2026-0412/ })).toHaveAttribute('title', 'Read-only replay')
  await user.click(screen.getByRole('button', { name: 'Blocked 1' }))
  const reviewed = await screen.findByRole('button', { name: 'Review invoice INV-2026-0421' })
  expect(reviewed).toHaveAttribute('aria-current', 'true')
  expect(reviewed.closest('tr')).toHaveClass('bg-muted')
  expect(await screen.findByText(/The bank names Tran Minh Quang, a supplier already in your registry/)).toBeVisible()
  const sandbox = screen.getByText(/Gaian returns one fixed holder name/)
  expect(sandbox.closest('details')).not.toHaveAttribute('open')
  expect(screen.getByText('Name from the bank via Gaian (sandbox)')).toBeVisible()
  const demo = within(await screen.findByRole('navigation', { name: 'Recorded demo' }))
  expect(demo.getAllByRole('link').map((link) => link.textContent?.trim().replace(/\s+/g, ' '))).toEqual([
    '1. Inbox', '2. Blocked invoice', '3. Batch', '4. Payout', '5. Passport', 'Next',
  ])
  expect(demo.getByRole('link', { name: '1. Inbox' })).toHaveAttribute('aria-current', 'step')
  expect(screen.getByText(/The quote countdown and re-pricing are shown in live mode only/)).toBeVisible()
})

it('validates a candidate token before committing it and names the operator', async () => {
  sessionStorage.clear()
  const setOperatorToken = vi.fn(httpApi.setOperatorToken)
  const getOperator = vi.fn()
    .mockRejectedValueOnce(new ApiResponseError(401, 'Invalid operator'))
    .mockResolvedValueOnce({ name: 'Alice' })
  open('/app/', { ...fixturesApi, getMeta: liveMeta, getOperator, setOperatorToken, hasOperatorToken: httpApi.hasOperatorToken })
  const user = userEvent.setup()
  await user.click(await screen.findByRole('button', { name: 'Operator sign-in' }))
  const dialog = within(screen.getByRole('dialog'))
  await user.type(dialog.getByLabelText('Operator token'), 'bad-test-value')
  await user.click(dialog.getByRole('button', { name: 'Sign in' }))
  expect(await dialog.findByRole('alert')).toHaveTextContent('That token was not accepted.')
  expect(setOperatorToken).not.toHaveBeenCalled()
  await user.clear(dialog.getByLabelText('Operator token'))
  await user.type(dialog.getByLabelText('Operator token'), 'good-test-value')
  await user.click(dialog.getByRole('button', { name: 'Sign in' }))
  expect(await screen.findByText('Signed in as Alice')).toBeVisible()
  sessionStorage.clear()
  expect(getOperator.mock.calls).toEqual([['bad-test-value'], ['good-test-value']])
})

it('uses the passport index, with a paid date and links to the record and payment hash', async () => {
  const listBatches = vi.fn(fixturesApi.listBatches)
  open('/app/passports', { ...fixturesApi, listBatches, getMeta: liveMeta })
  const table = within(await screen.findByRole('table', { name: 'Passports' }))
  expect(table.getByRole('columnheader', { name: 'Date paid' })).toBeVisible()
  expect(table.getByText('10 Dec 2026, 18:32 UTC')).toBeVisible()
  expect(table.getByText('95.84 USDC')).toBeVisible()
  expect(table.getByRole('link', { name: 'INV-2026-0412' })).toHaveAttribute('href', expect.stringContaining('/app/passports/'))
  expect(table.getByRole('link', { name: /^af2fc93/ })).toHaveAttribute('href', expect.stringContaining('stellar.expert'))
  expect(listBatches).not.toHaveBeenCalled()
})

it('presents the loudest payout action in the decision with amounts before any vote', async () => {
  const invoice = await fixturesApi.getInvoice('new_payee')
  const payoutId = 'decision-case'
  const reapprovePayout = vi.fn()
  open(`/app/payouts/${payoutId}`, {
    ...fixturesApi,
    getMeta: liveMeta,
    subscribePayout: (_id, onEvent) => {
      onEvent({ payoutId, step: 'needs_reapproval', at: '2026-12-10T07:19:00Z', message: 'Quote exceeds ceiling',
        stellarStatus: 'none', gaianStatus: 'none', txHash: null, orderId: null, xdrChecks: null })
      return () => {}
    },
    getPayout: async () => ({
      id: payoutId, invoiceId: invoice.id, invoiceNumber: invoice.invoiceNumber, supplierName: invoice.supplierName,
      fiatAmount: invoice.amount, fiatCurrency: invoice.currency, approvedCeilingUsdc: '100.0000000',
      paidAt: null, state: 'needs_reapproval', outcome: null, holderName: invoice.vop.bankName,
      decision: { round: 1, quoteId: 'quote', reason: 'Quote exceeds ceiling', quoteUsdc: '105.0000000', ceilingUsdc: '100.0000000', ceilingAfterApprovalUsdc: '107.1000000',
        fundedUsdc: '110.0000000', quoteExpiresAt: new Date(Date.now() + 90_000).toISOString(),
        holderName: null, requiredApprovals: 2, approvals: [{ operator: 'Alice', at: '2026-12-10T07:19:00Z' }] },
    }),
    reapprovePayout,
  })
  expect(await screen.findByText(/New quote 105.00 USDC for 1,180,000 VND/)).toBeVisible()
  expect(screen.getByText(/Approved ceiling 100.00 USDC/)).toBeVisible()
  expect(screen.getByText('+5.00 USDC (+5.00%)')).toBeVisible()
  expect(screen.getByText(/Approvals: 1 of 2/)).toBeVisible()
  expect(screen.getByText('INV-2026-0418 · Tran Minh Quang Design Studio · 1,180,000 VND · ceiling 100.00 USDC')).toBeVisible()
  expect(screen.getByText('Ceiling after approval 107.10 USDC')).toHaveTextContent('Ceiling after approval 107.10 USDC (quote + 2% margin)')
  expect(screen.getByText('New quote · 105.00 USDC · Approved ceiling 107.10 USDC')).toBeVisible()
  expect(screen.queryByRole('progressbar')).not.toBeInTheDocument()
  expect(within(screen.getByRole('list', { name: 'Votes on the new quote' })).getAllByRole('listitem')[0]).toHaveTextContent('Alice 07:19 UTC')
  expect(screen.getByRole('button', { name: 'Approve up to 107.10 USDC' })).toBeDisabled()
  expect(reapprovePayout).not.toHaveBeenCalled()
})

it.each(['in_batch', 'paid'] as const)('maps a stale-selection 409 to the current %s record', async (status) => {
  const invoice = await fixturesApi.getInvoice('new_payee')
  const persisted = { ...invoice, status, batchId: 'batch-418', payoutId: status === 'paid' ? 'payout-418' : null }
  const createBatch = vi.fn().mockRejectedValue(new ApiResponseError(409, 'A payable batch already exists for this invoice'))
  open('/app/', {
    ...fixturesApi, getMeta: liveMeta, hasOperatorToken: () => true, getOperator: async () => ({ name: 'Alice' }),
    listInvoices: async () => [invoice], getInvoice: async () => persisted, createBatch,
  })
  const user = userEvent.setup()
  await screen.findByText('Signed in as Alice')
  const checkbox = await screen.findByRole('checkbox', { name: 'Include INV-2026-0418 in batch' })
  const viewed = checkbox.closest('tr')
  expect(viewed).toHaveClass('bg-muted')
  expect(screen.getByText('Select invoices')).toBeVisible()
  await user.click(checkbox)
  expect(viewed).toHaveAttribute('data-state', 'selected')
  expect(viewed).toHaveClass('data-[state=selected]:bg-accent')
  expect(screen.getByText('1 invoice · 1,180,000 VND · 2 approvals needed')).toBeVisible()
  await user.click(screen.getByRole('button', { name: 'Approve batch' }))
  const dialog = within(await screen.findByRole('dialog', { name: 'Approve batch' }))
  expect(await dialog.findByRole('alert')).toHaveTextContent(`INV-2026-0418 is already ${status === 'paid' ? 'paid' : 'in a batch'}.`)
  const link = dialog.getByRole('link', { name: status === 'paid' ? 'Open passport' : 'Open batch' })
  expect(link).toHaveAttribute('href', status === 'paid' ? '/app/passports/payout-418' : '/app/batches#batch-batch-418')
  expect(dialog.queryByRole('button', { name: 'Try again' })).not.toBeInTheDocument()
})

it('uses lifecycle status and a reason for all disabled checkboxes in live mode', async () => {
  const base = await fixturesApi.getInvoice('new_payee')
  const variants = [
    ['open', 'Needs 2 approvals', 'To review 2'], ['in_batch', 'In batch', 'To review 2'],
    ['paying', 'In payout', 'In payout 4'], ['needs_decision', 'Needs a decision', 'In payout 4'],
    ['paid', 'Paid', 'Paid 1'], ['blocked', 'Blocked', 'Blocked 1'],
    ['cancelled', 'Cancelled', 'In payout 4'], ['failed', 'Failed', 'In payout 4'],
  ] as const
  open('/app/', {
    ...fixturesApi, getMeta: liveMeta,
    listInvoices: async () => variants.map(([status]) => ({ ...base, id: status, status, invoiceNumber: `INV-${status}` })),
  })
  const table = within(await screen.findByRole('table', { name: 'Invoices' }))
  const filters = await screen.findByRole('group', { name: 'Invoice status' })
  const user = userEvent.setup()
  for (const [status, caption, filter] of variants) {
    const segment = within(filters).getByRole('button', { name: filter })
    if (segment.getAttribute('aria-pressed') !== 'true') await user.click(segment)
    const checkbox = table.getByRole('checkbox', { name: `Include INV-${status} in batch` })
    expect(within(checkbox.closest('tr')!).getByText(caption).querySelector('svg')).toHaveAttribute('aria-hidden', 'true')
    if (status === 'open') expect(checkbox).toBeEnabled()
    else {
      expect(checkbox).toBeDisabled()
      expect(checkbox).toHaveAccessibleDescription(caption)
      expect(checkbox).toHaveAttribute('title', caption)
    }
  }
})

it('keeps the filename as the accessible name when the uploaded invoice has no printed identifiers', async () => {
  const invoice = await fixturesApi.getInvoice('new_payee')
  const blank = { ...invoice, invoiceNumber: '', supplierName: '', vop: { ...invoice.vop, invoiceName: '' } }
  open('/app/', {
    ...fixturesApi, getMeta: liveMeta, hasOperatorToken: () => true, getOperator: async () => ({ name: 'Alice' }),
    listInvoices: async () => [], getInvoice: async () => blank, uploadInvoice: async () => blank,
  })
  const user = userEvent.setup()
  await screen.findByText('Signed in as Alice')
  await user.click(screen.getByRole('button', { name: 'Upload invoice' }))
  const dialog = within(await screen.findByRole('dialog', { name: 'Upload invoice' }))
  const file = new File(['mock document'], 'scanned.pdf', { type: 'application/pdf' })
  await user.upload(dialog.getByLabelText('Invoice file'), file)
  await user.click(await dialog.findByRole('combobox', { name: 'Supplier on this invoice' }))
  await user.click(await screen.findByRole('option', { name: 'New supplier…' }))
  await user.type(dialog.getByLabelText('Supplier name as printed on the invoice'), 'Supplier')
  await user.click(dialog.getByRole('button', { name: 'Upload invoice' }))
  expect(await screen.findByRole('button', { name: 'Review invoice scanned.pdf' })).toHaveTextContent('No invoice number')
  expect(await screen.findByRole('region', { name: 'Verification of scanned.pdf' })).toBeVisible()
  expect(screen.getAllByText('No supplier name given')[0]).toBeVisible()
  expect(screen.getByText('No name on the invoice')).toBeVisible()
})

it('brings the newly selected verdict into view on a narrow screen', async () => {
  open('/app/')
  const review = await screen.findByRole('button', { name: 'Review invoice INV-2026-0418' })
  const media = window.matchMedia.bind(window)
  const narrow = vi.spyOn(window, 'matchMedia').mockImplementation((query) => query === '(max-width: 1349px)'
    ? { ...media(query), matches: true } : media(query))
  const panel = document.getElementById('invoice-verdict')!
  const scroll = vi.fn()
  panel.scrollIntoView = scroll
  try {
    await userEvent.click(review)
    expect(await screen.findByRole('region', { name: 'Verification of INV-2026-0418' })).toBeVisible()
    expect(scroll).toHaveBeenCalledWith({ block: 'start' })
  } finally {
    narrow.mockRestore()
  }
})
