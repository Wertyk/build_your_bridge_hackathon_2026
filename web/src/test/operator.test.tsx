import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import App from '@/App'
import { ApiResponseError, type CountersignApi } from '@/data/api'
import { fixturesApi } from '@/data/fixtures'
import { httpApi } from '@/data/http'
import { ApiContext } from '@/data/useApi'

const tokenKey = 'countersign.operator-token'
const liveApi = {
  ...fixturesApi,
  getMeta: async () => ({ mode: 'live', network: 'testnet', recordedAt: null, recording: null } as const),
  setOperatorToken: httpApi.setOperatorToken,
  hasOperatorToken: httpApi.hasOperatorToken,
  getOperator: async (token = sessionStorage.getItem(tokenKey)) => ({ name: token?.startsWith('second') ? 'Second approver' : 'First approver' }),
  listInvoices: async () => (await fixturesApi.listInvoices()).map((invoice) => invoice.id === 'match'
    ? { ...invoice, status: 'open' as const, batchId: null, payoutId: null } : invoice),
}

function renderAt(path: string, api: CountersignApi = liveApi) {
  window.history.replaceState(null, '', path)
  return render(<ApiContext.Provider value={api}><App /></ApiContext.Provider>)
}

async function signIn(user: ReturnType<typeof userEvent.setup>, token: string) {
  const dialog = within(await screen.findByRole('dialog', { name: /^(Operator sign-in|Switch from .*)$/ }))
  const field = dialog.getByLabelText('Operator token')
  expect(field).toHaveAttribute('type', 'password')
  await user.type(field, token)
  await user.click(dialog.getByRole('button', { name: /^(Sign in|Switch operator)$/ }))
}

beforeEach(() => {
  sessionStorage.clear()
  localStorage.clear()
})
afterEach(() => vi.unstubAllGlobals())

it('opens sign-in before creating a batch, resumes the action and switches operators', async () => {
  const user = userEvent.setup()
  const createBatch = vi.fn(fixturesApi.createBatch)
  renderAt('/app/', { ...liveApi, createBatch })

  await user.click(await screen.findByRole('checkbox', { name: 'Include INV-2026-0412 in batch' }))
  await user.click(await screen.findByRole('button', { name: 'Approve batch' }))
  expect(createBatch).not.toHaveBeenCalled()

  await signIn(user, 'first-test-operator')
  const review = within(await screen.findByRole('dialog', { name: 'Approve batch' }))
  expect(createBatch).toHaveBeenCalledExactlyOnceWith(['match'])
  await user.click(review.getByRole('button', { name: 'Cancel' }))
  expect(screen.getByText('Signed in as First approver')).toBeVisible()

  await user.click(screen.getByRole('button', { name: 'Switch operator' }))
  const switching = within(await screen.findByRole('dialog', { name: 'Switch from First approver' }))
  const field = switching.getByLabelText('Operator token')
  await user.type(field, 'first-test-operator')
  await user.click(switching.getByRole('button', { name: 'Switch operator' }))
  expect(await switching.findByRole('alert')).toHaveTextContent('Use a different operator token to switch.')
  expect(sessionStorage.getItem(tokenKey)).toBe('first-test-operator')
  await user.clear(field)
  await signIn(user, 'second-test-operator')
  expect(await screen.findByText('Second approver is signing now')).toHaveAttribute('role', 'status')
  expect(screen.getByText('Signed in as Second approver')).toBeVisible()
  expect(sessionStorage.getItem(tokenKey)).toBe('second-test-operator')
  expect(localStorage.length).toBe(0)
  expect(window.location.href).not.toContain('test-operator')
  await user.click(screen.getByRole('button', { name: 'Sign out' }))
  expect(sessionStorage.getItem(tokenKey)).toBeNull()
})

it('prompts after a 401 and retries the same action with the replacement token', async () => {
  const user = userEvent.setup()
  const batch = await fixturesApi.getBatch('batch-match')
  const fetchMock = vi.fn()
    .mockResolvedValueOnce(Response.json({ detail: 'A valid operator token is required' }, { status: 401 }))
    .mockResolvedValueOnce(Response.json(batch))
  vi.stubGlobal('fetch', fetchMock)
  sessionStorage.setItem(tokenKey, 'expired-test-operator')
  renderAt('/app/', { ...liveApi, createBatch: httpApi.createBatch })

  await user.click(await screen.findByRole('checkbox', { name: 'Include INV-2026-0412 in batch' }))
  await user.click(await screen.findByRole('button', { name: 'Approve batch' }))
  expect(await screen.findByText(/Check it with your Countersign operator/)).toBeVisible()
  expect(sessionStorage.getItem(tokenKey)).toBeNull()
  await signIn(user, 'valid-test-operator')
  expect(await screen.findByRole('dialog', { name: 'Approve batch' })).toBeVisible()
  expect(fetchMock).toHaveBeenCalledTimes(2)
  expect(new Headers(fetchMock.mock.calls[1][1].headers).get('Authorization')).toBe('Bearer valid-test-operator')
})

it('keeps one payout key through a double click, a network failure and a fresh render', async () => {
  const user = userEvent.setup()
  const recorded = (await fixturesApi.listBatches())[0]
  const batch = { ...recorded, status: 'approved', payoutId: null } as const
  let fail!: (error: Error) => void
  const startPayout = vi.fn<CountersignApi['startPayout']>()
    .mockImplementationOnce(() => new Promise((_, reject) => { fail = reject }))
    .mockResolvedValueOnce({ id: recorded.payoutId! })
  const api = { ...liveApi, listBatches: async () => [batch], startPayout }
  sessionStorage.setItem(tokenKey, 'test-operator')
  const first = renderAt('/app/batches', api)

  const start = await screen.findByRole('button', { name: 'Start payout' })
  await screen.findByText('Signed in as First approver')
  act(() => {
    start.click()
    start.click()
  })
  expect(startPayout).toHaveBeenCalledOnce()
  expect(screen.getByText('Starting payout…')).toBeVisible()
  await act(async () => fail(new Error('offline')))
  expect(screen.getByRole('alert')).toHaveTextContent('Could not start the payout')
  const key = sessionStorage.getItem(`countersign.payout-key.${batch.id}`)
  expect(key).toMatch(/^[a-f0-9-]{36}$/)

  first.unmount()
  sessionStorage.removeItem(tokenKey)
  renderAt('/app/batches', api)
  await user.click(await screen.findByRole('button', { name: 'Start payout' }))
  expect(startPayout).toHaveBeenCalledOnce()
  await signIn(user, 'test-operator')
  expect(startPayout.mock.calls).toEqual([[batch.id, key], [batch.id, key]])
  expect(window.location.pathname).toBe(`/app/payouts/${recorded.payoutId}`)
  expect(await screen.findByRole('heading', { name: 'Payout timeline' })).toBeVisible()
})

it('resumes an awaiting batch and starts payout from its dialog after a second operator signs', async () => {
  const user = userEvent.setup()
  const invoice = await fixturesApi.getInvoice('new_payee')
  const recorded = (await fixturesApi.listBatches())[0]
  const awaiting = await fixturesApi.getBatch('batch-match')
  const at = recorded.approvals[0].at
  const batch = { ...awaiting, invoiceIds: [invoice.id], requiredApprovals: 2 }
  const firstApproval = { approver: 'First approver', at, source: 'countersign', kind: 'batch', ceilingUsdc: batch.ceilingUsdc } as const
  const approveBatch = vi.fn<CountersignApi['approveBatch']>()
    .mockResolvedValueOnce({ ...batch, approvals: [firstApproval] })
    .mockResolvedValueOnce({
      ...batch,
      status: 'approved',
      approvals: [firstApproval, { approver: 'Second approver', at, source: 'countersign', kind: 'batch', ceilingUsdc: batch.ceilingUsdc }],
    })
  const startPayout = vi.fn<CountersignApi['startPayout']>()
    .mockRejectedValueOnce(new ApiResponseError(409, 'Payout is temporarily unavailable'))
    .mockResolvedValueOnce({ id: recorded.payoutId! })
  sessionStorage.setItem(tokenKey, 'first-test-operator')
  renderAt('/app/batches', {
    ...liveApi,
    listBatches: async () => [batch],
    getBatch: async () => batch,
    approveBatch,
    startPayout,
  })

  await user.click(await screen.findByRole('button', { name: 'Review approvals' }))
  const review = () => within(screen.getByRole('dialog', { name: 'Approve batch' }))
  expect(review().queryByRole('button', { name: 'Start payout' })).not.toBeInTheDocument()
  await user.click(await review().findByRole('button', { name: /^Approve as .* · up to / }))
  expect(await review().findByText('1 of 2')).toBeVisible()
  expect(review().queryByRole('button', { name: 'Start payout' })).not.toBeInTheDocument()
  expect(review().getByRole('button', { name: /^Approve as .* · up to / })).toBeDisabled()
  expect(review().getByText(/You approved at 18:31 UTC/)).toBeVisible()
  expect(review().getByRole('button', { name: 'Switch operator' })).toHaveClass('bg-primary')

  await user.click(review().getByRole('button', { name: 'Switch operator' }))
  await signIn(user, 'second-test-operator')
  expect(review().getByText('First approver approved at 18:31 UTC. Your approval completes the batch')).toBeVisible()
  await user.click(review().getByRole('button', { name: 'Approve as Second approver · up to 100.00 USDC' }))
  expect(await review().findByText('2 of 2')).toBeVisible()
  expect(review().getByText('Second approver')).toBeVisible()
  expect(sessionStorage.getItem(tokenKey)).toBe('second-test-operator')
  const start = review().getByRole('button', { name: 'Start payout' })
  await user.click(start)
  expect(await review().findByRole('alert')).toHaveTextContent('Payout is temporarily unavailable')
  await user.click(start)
  expect(startPayout.mock.calls[0]).toEqual(startPayout.mock.calls[1])
  expect(await screen.findByRole('heading', { name: 'Payout timeline' })).toBeVisible()
})

it('uploads an invoice from an empty inbox, reports API detail and selects the returned invoice', async () => {
  const user = userEvent.setup()
  const invoice = await fixturesApi.getInvoice('match')
  const uploadInvoice = vi.fn<CountersignApi['uploadInvoice']>()
    .mockRejectedValueOnce(new ApiResponseError(400, 'No VietQR found in the invoice'))
    .mockResolvedValueOnce(invoice)
  renderAt('/app/', { ...liveApi, listInvoices: async () => [], uploadInvoice })

  await user.click(await screen.findByRole('button', { name: 'Upload invoice' }))
  expect(uploadInvoice).not.toHaveBeenCalled()
  await signIn(user, 'test-operator')
  const dialog = within(await screen.findByRole('dialog', { name: 'Upload invoice' }))
  const file = new File(['mock document'], 'invoice.pdf', { type: 'application/pdf' })
  await user.upload(dialog.getByLabelText('Invoice file'), file)
  expect(dialog.getByRole('button', { name: 'Choose file' })).toBeVisible()
  expect(dialog.getByText(/invoice.pdf · .* KB/)).toBeVisible()
  const supplier = await dialog.findByRole('combobox', { name: 'Supplier on this invoice' })
  expect(supplier).toBeRequired()
  expect(supplier).toHaveAccessibleDescription('Compared with the name the bank returns')
  expect(dialog.getByRole('button', { name: 'Upload invoice' })).toBeDisabled()
  await user.click(supplier)
  await user.click(await screen.findByRole('option', { name: invoice.supplierName }))
  await user.type(dialog.getByLabelText(/Invoice number/), invoice.invoiceNumber)
  await user.click(dialog.getByRole('button', { name: 'Upload invoice' }))
  expect(await dialog.findByRole('alert')).toHaveTextContent('No VietQR found in the invoice')
  await user.click(dialog.getByRole('button', { name: 'Upload invoice' }))

  const selected = await screen.findByRole('button', { name: `Review invoice ${invoice.invoiceNumber}` })
  expect(selected).toHaveAttribute('aria-current', 'true')
  expect(await screen.findByRole('region', { name: `Verification of ${invoice.invoiceNumber}` })).toBeVisible()
  expect(uploadInvoice).toHaveBeenLastCalledWith({
    file, supplierName: invoice.supplierName, invoiceNumber: invoice.invoiceNumber,
  })
})

const earlierPaymentHash = 'b'.repeat(64)
const earlierPayoutReason = 'Same bank account and amount as an earlier payout made from the command line.'

it.each([
  ['earlier invoice', {
    reason: 'Same bank account and amount as an earlier invoice.',
    invoiceUrl: '/api/invoices/match',
    paymentTxHash: null,
  }],
  ['earlier payout with a payment', {
    reason: earlierPayoutReason,
    invoiceUrl: null,
    paymentTxHash: earlierPaymentHash,
  }],
  ['earlier payout without a payment', {
    reason: earlierPayoutReason,
    invoiceUrl: null,
    paymentTxHash: null,
  }],
] as const)('shows a warning about an %s in the verdict and approval', async (_, duplicateWarning) => {
  const user = userEvent.setup()
  const invoice = await fixturesApi.getInvoice('new_payee')
  const batch = await fixturesApi.getBatch('batch-match')
  const duplicate = {
    ...invoice,
    vop: { ...invoice.vop, outcome: 'POSSIBLE_DUPLICATE' as const },
    duplicateWarning,
  }
  sessionStorage.setItem(tokenKey, 'test-operator')
  renderAt(`/app/?invoice=${invoice.id}`, {
    ...liveApi,
    listInvoices: async () => [duplicate],
    getInvoice: async () => duplicate,
    createBatch: async () => ({ ...batch, invoiceIds: [invoice.id], requiredApprovals: 2 }),
  })

  function checkWarning(container: ReturnType<typeof within>) {
    const warning = container.getByText(duplicateWarning.reason).closest('p')!
    expect(warning).toBeVisible()
    const links = within(warning)
    if (duplicateWarning.invoiceUrl) {
      expect(links.getByRole('link', { name: 'Earlier invoice' })).toHaveAttribute('href', '/app/invoices/match')
    } else if (duplicateWarning.paymentTxHash) {
      const payment = within(links.getByRole('group', { name: 'Earlier payment' }))
      expect(payment.getByRole('link', { name: earlierPaymentHash })).toHaveAttribute(
        'href', `https://stellar.expert/explorer/testnet/tx/${earlierPaymentHash}`,
      )
    } else {
      expect(links.queryByRole('link')).toBeNull()
    }
  }

  const verdict = await screen.findByRole('region', { name: `Verification of ${invoice.invoiceNumber}` })
  checkWarning(within(verdict))
  await user.click(await screen.findByRole('checkbox', { name: `Include ${invoice.invoiceNumber} in batch` }))
  await user.click(screen.getByRole('button', { name: 'Approve batch' }))
  const dialog = within(await screen.findByRole('dialog', { name: 'Approve batch' }))
  await dialog.findByText(duplicateWarning.reason)
  checkWarning(dialog)
})

it('keeps a pending upload after a rejected token and resumes it with the verified operator', async () => {
  const user = userEvent.setup()
  const file = new File(['mock document'], 'draft.pdf', { type: 'application/pdf' })
  const invoice = await fixturesApi.getInvoice('new_payee')
  const uploadInvoice = vi.fn<CountersignApi['uploadInvoice']>()
    .mockRejectedValueOnce(new ApiResponseError(401, 'Invalid operator'))
    .mockResolvedValueOnce(invoice)
  sessionStorage.setItem(tokenKey, 'expired-test-operator')
  renderAt('/app/', { ...liveApi, uploadInvoice })
  await screen.findByText('Signed in as First approver')
  await user.click(screen.getByRole('button', { name: 'Upload invoice' }))
  const upload = within(await screen.findByRole('dialog', { name: 'Upload invoice' }))
  await user.upload(upload.getByLabelText('Invoice file'), file)
  await user.click(await upload.findByRole('combobox', { name: 'Supplier on this invoice' }))
  await user.click(await screen.findByRole('option', { name: 'New supplier…' }))
  await user.type(upload.getByLabelText('Supplier name as printed on the invoice'), invoice.supplierName)
  await user.click(upload.getByRole('button', { name: 'Upload invoice' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('Your upload will continue after sign-in.')
  await signIn(user, 'second-test-operator')
  expect(await screen.findByText('Invoice uploaded.')).toBeVisible()
  expect(uploadInvoice).toHaveBeenCalledTimes(2)
  expect(uploadInvoice.mock.calls[0]).toEqual(uploadInvoice.mock.calls[1])
})
