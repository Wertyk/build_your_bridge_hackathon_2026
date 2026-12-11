import { toVerdictView } from '@/features/verdict/model'
import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it, vi } from 'vitest'

import App from '@/App'
import type { CountersignApi } from '@/data/api'
import { fixturesApi } from '@/data/fixtures'
import { ApiContext } from '@/data/useApi'
import { formatUsdcCeiling, formatUsdcDifference } from '@/lib/money'

function open(path: string, api: CountersignApi = fixturesApi) {
  window.history.replaceState(null, '', path)
  render(<ApiContext.Provider value={api}><App /></ApiContext.Provider>)
}

it('rounds every nonzero fraction of a ceiling cent up and rounds the percentage to nearest', () => {
  expect(formatUsdcCeiling('1.2500001')).toBe('1.26 USDC')
  expect(formatUsdcCeiling('999.9999999')).toBe('1,000.00 USDC')
  expect(formatUsdcDifference('1.2800000', '1.2700000')).toBe('+0.01 USDC (+0.79%)')
})

it('waits for the stream to reach Paid even when the replay summary is already completed', async () => {
  const passport = (await fixturesApi.listPassports())[0]
  let receive: Parameters<CountersignApi['subscribePayout']>[1] | undefined
  open(`/app/payouts/${passport.payoutId}`, {
    ...fixturesApi,
    subscribePayout: (_id, onEvent) => { receive = onEvent; return () => {} },
  })
  expect(await screen.findByText(/Replaying recorded run · stage 0 of 11/)).toBeVisible()
  expect(screen.queryByRole('link', { name: /Open payment passport/ })).toBeNull()
  act(() => receive?.({
    payoutId: passport.payoutId, step: 'ordered', stellarStatus: 'none', gaianStatus: 'awaiting_deposit',
    at: '2026-12-10T18:32:00Z', txHash: null, message: null, orderId: 'recorded-order', xdrChecks: null,
  }))
  expect(screen.getByText('Replaying recorded run · stage 4 of 11')).toHaveAttribute('role', 'status')
  expect(screen.queryByRole('link', { name: /Open payment passport/ })).toBeNull()
  act(() => receive?.({
    payoutId: passport.payoutId, step: 'completed', stellarStatus: 'confirmed', gaianStatus: 'completed',
    at: '2026-12-10T18:32:10Z', txHash: passport.paymentTxHash, message: null, orderId: null, xdrChecks: null,
  }))
  expect(await screen.findByRole('link', { name: /Open payment passport/ })).toBeVisible()
  expect(screen.getAllByText('Not reported').length).toBeGreaterThan(0)
})

it('filters the inbox and points a held invoice to its own payout', async () => {
  const invoices = await fixturesApi.listInvoices()
  const held = { ...invoices.find(({ id }) => id === 'new_payee')!, status: 'needs_decision' as const, payoutId: 'held-row' }
  open('/app/', {
    ...fixturesApi,
    listInvoices: async () => invoices.map((invoice) => invoice.id === held.id ? held : invoice),
    getInvoice: (id) => id === held.id ? Promise.resolve(held) : fixturesApi.getInvoice(id),
  })
  const filter = await screen.findByRole('group', { name: 'Invoice status' })
  expect(within(filter).getByRole('button', { name: 'To review 0' })).toHaveAttribute('aria-pressed', 'false')
  expect(within(filter).getByRole('button', { name: 'In payout 1' })).toHaveAttribute('aria-pressed', 'true')
  const table = within(await screen.findByRole('table', { name: 'Invoices' }))
  expect(table.getByText('Needs a decision')).toBeVisible()
  expect(table.getByRole('link', { name: 'Open payout' })).toHaveAttribute('href', '/app/payouts/held-row')
  expect(await screen.findByText('In payout', { selector: 'span' })).toBeVisible()
})

it('lets the operator select a registry name or explicitly enter a new supplier', async () => {
  const listSuppliers = vi.fn(async () => [{ name: 'Registered Supply' }])
  const user = userEvent.setup()
  open('/app/', {
    ...fixturesApi,
    getMeta: async () => ({ ...await fixturesApi.getMeta(), mode: 'live' }),
    hasOperatorToken: () => true,
    getOperator: async () => ({ name: 'Alice' }),
    listSuppliers,
  })
  await screen.findByText('Signed in as Alice')
  await user.click(screen.getByRole('button', { name: 'Upload invoice' }))
  const supplier = await screen.findByRole('combobox', { name: 'Supplier on this invoice' })
  await user.click(supplier)
  await user.type(supplier, 'Reg')
  await user.click(await screen.findByRole('option', { name: 'Registered Supply' }))
  expect(supplier).toHaveValue('Registered Supply')
  await user.click(supplier)
  await user.clear(supplier)
  await user.type(supplier, 'New')
  await user.click(await screen.findByRole('option', { name: 'New supplier…' }))
  expect(screen.getByLabelText('Supplier name as printed on the invoice')).toHaveAccessibleDescription(
    'Not in your registry. Countersign checks the name with the bank: a close match needs two approvals, a mismatch is blocked.',
  )
  expect(listSuppliers).toHaveBeenCalledTimes(1)
})

it('uses different bank facts for Blocked and New payee and shows the Paid record in the verdict', async () => {
  const user = userEvent.setup()
  open('/app/')
  expect(await screen.findByText(/already in your registry under different accounts/)).toBeVisible()
  expect(within(screen.getByRole('region', { name: /Verification of INV-2026-0418/ })).getByText('Needs 2 approvals')).toBeVisible()
  const filters = await screen.findByRole('group', { name: 'Invoice status' })
  await user.click(within(filters).getByRole('button', { name: 'Blocked 1' }))
  expect(await screen.findByText(/a supplier already in your registry, but this account is not on file/)).toBeVisible()
  const copy = vi.spyOn(navigator.clipboard, 'writeText')
  await user.click(screen.getByRole('button', { name: 'Copy evidence' }))
  expect(await screen.findByText('Evidence copied.')).toBeVisible()
  expect(copy).toHaveBeenCalledWith(expect.stringMatching(/Invoice: INV-2026-0421.*Supplier:.*Account in this QR:.*At the bank:.*On file for this supplier:.*Outcome: Blocked.*Received:.*UTC/))
  copy.mockRestore()
  await user.click(within(filters).getByRole('button', { name: 'Paid 1' }))
  const verdict = within(await screen.findByRole('region', { name: 'Verification of INV-2026-0412' }))
  expect(await verdict.findByText('Paid 10 Dec')).toBeVisible()
  expect(verdict.getByRole('link', { name: 'Open passport' })).toHaveAttribute('href', expect.stringContaining('/app/passports/'))
  expect(verdict.queryByText(/Needs .* approval/)).toBeNull()
})

it('starts an approved multi-invoice batch and renders payout and passport links per row', async () => {
  const rows = (await fixturesApi.listInvoices()).filter(({ vop }) => !vop.blocked)
  const paid = (await fixturesApi.listPassports())[0]
  const [first, second] = rows
  const batch = {
    ...await fixturesApi.getBatch('batch-match'), id: 'multi', invoiceIds: rows.map(({ id }) => id),
    status: 'approved' as const, ceilingUsdc: '101.2500000', requiredApprovals: 1, approvals: (await fixturesApi.getPassport(paid.payoutId)).approvals,
    rows: rows.map(({ id }) => ({ invoiceId: id, payoutId: null, state: null, outcome: null })),
  }
  const startPayout = vi.fn(async () => ({ id: paid.payoutId }))
  const started = {
    ...batch, status: 'needs_decision' as const,
    rows: [
      { invoiceId: first.id, payoutId: paid.payoutId, state: 'remainder_returned' as const, outcome: 'completed' as const },
      { invoiceId: second.id, payoutId: 'held-row', state: 'needs_reapproval' as const, outcome: null },
    ],
  }
  const listBatches = vi.fn().mockResolvedValueOnce([batch]).mockResolvedValue([started])
  const api: CountersignApi = {
    ...fixturesApi, getMeta: async () => ({ ...await fixturesApi.getMeta(), mode: 'live' }),
    hasOperatorToken: () => true, getOperator: async () => ({ name: 'Alice' }),
    listBatches, startPayout, getBatch: async () => started,
    getPayout: async (id) => {
      const completed = await fixturesApi.getPayout(paid.payoutId)
      return id === paid.payoutId ? completed : {
        ...completed, id, invoiceId: second.id, approvedCeilingUsdc: '1.3362002',
        state: 'needs_reapproval', outcome: null,
      }
    },
  }
  open('/app/batches', api)
  const user = userEvent.setup()
  await user.click(await screen.findByRole('button', { name: 'Start payout' }))
  expect(startPayout).toHaveBeenCalledWith('multi', expect.any(String))
  const table = within(await screen.findByRole('table', { name: 'Batches' }))
  expect(await table.findByRole('link', { name: 'Open passport for INV-2026-0412' })).toHaveAttribute('href', `/app/passports/${paid.payoutId}`)
  expect(table.getByRole('link', { name: 'Open payout for INV-2026-0418' })).toHaveAttribute('href', '/app/payouts/held-row')
  expect(table.getByText('3,630,000 VND')).toBeVisible()
  expect(table.getByText('101.34 USDC')).toBeVisible()
  expect(table.getByText('re-approved')).toBeVisible()
  await user.click(table.getByRole('button', { name: 'Review approvals' }))
  const dialog = within(await screen.findByRole('dialog'))
  expect(await dialog.findByText('Needs a decision')).toBeVisible()
  expect(dialog.getByRole('link', { name: 'Open passport for INV-2026-0412' })).toHaveAttribute('href', `/app/passports/${paid.payoutId}`)
})

it.each([
  ['DETAILS_CHANGED', true, 'The bank names Tran Minh Quang, and this account is on file for them, not for Mekong Print.'],
  ['DETAILS_CHANGED', false, 'The bank names Tran Minh Quang, a supplier already in your registry, but this account is not on file for them.'],
  ['DETAILS_CHANGED', null, null],
  ['DUPLICATE_INVOICE', false, null],
  ['POSSIBLE_DUPLICATE', false, null],
  ['NEW_PAYEE', true, null],
  ['NEW_PAYEE', false, 'The bank names Tran Minh Quang, already in your registry under different accounts. Two approvers must confirm this is a new account for them.'],
] as const)('uses the verified bank account fact for %s (%s)', async (outcome, onFile, expected) => {
  const invoice = await fixturesApi.getInvoice('details_changed')
  expect(toVerdictView({
    ...invoice,
    supplierName: 'Mekong Print',
    vop: {
      ...invoice.vop,
      outcome,
      blocked: outcome === 'DETAILS_CHANGED' || outcome === 'DUPLICATE_INVOICE',
      bankNameSupplierAccountOnFile: onFile,
    },
  }).bankNameFact).toBe(expected)
})
