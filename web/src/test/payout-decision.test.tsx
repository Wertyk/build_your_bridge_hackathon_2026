import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it, vi } from 'vitest'

import App from '@/App'
import { ApiResponseError, type CountersignApi } from '@/data/api'
import { fixturesApi } from '@/data/fixtures'
import { httpApi } from '@/data/http'
import type { PayoutDecision, PayoutEvent, PayoutSummary } from '@/data/types'
import { ApiContext } from '@/data/useApi'
import { decisionView, payoutEventKey, presentTimeline } from '@/features/payout/model'

const hold: PayoutEvent = {
  payoutId: 'payout',
  step: 'needs_reapproval',
  at: '2026-12-10T18:32:00Z',
  stellarStatus: 'none',
  gaianStatus: 'none',
  message: 'Bank account holder changed since approval: PHẠM THỊ HẰNG',
  txHash: null,
  orderId: null,
  xdrChecks: null,
}

const quote = { round: 1, quoteId: 'held-quote' }

const cancelled: PayoutEvent = { ...hold, step: 'cancelled', message: null, at: '2026-12-10T18:33:00Z' }
const returned: PayoutEvent = { ...cancelled, step: 'remainder_returned', at: '2026-12-10T18:33:01Z' }
const response = (state: PayoutDecision['state']): PayoutDecision =>
  ({ id: hold.payoutId, state, ceilingUsdc: '1234.5600001' })

function renderHold({ mode = 'live', signedIn = true, ...overrides }: Partial<CountersignApi> & {
  mode?: 'live' | 'replay'
  signedIn?: boolean
} = {}) {
  window.history.replaceState(null, '', '/app/payouts/payout')
  let name = 'Alice'
  const summary: PayoutSummary = {
    id: hold.payoutId, invoiceId: 'new_payee', invoiceNumber: 'INV-2026-0418', supplierName: 'Tran Minh Quang Design Studio',
    fiatAmount: '1180000.0000000', fiatCurrency: 'VND', approvedCeilingUsdc: '1000.0000000',
    state: 'needs_reapproval', paidAt: null, outcome: null, holderName: 'PHẠM THỊ HẰNG',
    decision: {
      ...quote,
      reason: hold.message!, holderName: 'PHẠM THỊ HẰNG', quoteUsdc: '1234.5600001',
      ceilingUsdc: '1000.0000000', ceilingAfterApprovalUsdc: '1259.2512002', fundedUsdc: '1500.0000000', quoteExpiresAt: new Date(Date.now() + 100_000).toISOString(),
      requiredApprovals: 2, approvals: [],
    },
  }
  const getPayout = vi.fn(async () => summary)
  const submit = overrides.reapprovePayout
  const subscribePayout = vi.fn<CountersignApi['subscribePayout']>().mockImplementation((_id, onEvent, handlers) => {
    onEvent(hold)
    handlers?.onEnd?.()
    return () => {}
  })
  render(
    <ApiContext.Provider value={{
      ...fixturesApi,
      getMeta: async () => ({ mode, network: 'testnet', recordedAt: null, recording: null }),
      hasOperatorToken: () => signedIn,
      getOperator: async (token) => {
        if (token) name = 'Bob'
        return { name }
      },
      setOperatorToken: () => {},
      getPayout,
      subscribePayout,
      ...overrides,
      reapprovePayout: submit && (async (id, binding) => {
        const result = await submit(id, binding)
        if (summary.decision && result.state === 'needs_reapproval') {
          summary.decision = { ...summary.decision, approvals: [{ operator: name, at: hold.at }] }
        }
        return result
      }) || fixturesApi.reapprovePayout,
    }}>
      <App />
    </ApiContext.Provider>,
  )
  return { subscribe: subscribePayout, getPayout, summary }
}

it('derives decision access and the exact message from the last event', () => {
  expect(decisionView([hold], 'replay', true)).toMatchObject({
    visible: true, reason: hold.message, disabledReason: 'Read-only demo: decisions are disabled.',
  })
  expect(decisionView([hold], 'live', false)).toMatchObject({
    visible: true, reason: hold.message, disabledReason: 'Sign in as an operator to decide.',
  })
  expect(decisionView([hold], 'live', true)).toMatchObject({ visible: true, reason: hold.message, disabledReason: null })
  expect(decisionView([hold, cancelled], 'live', true)).toMatchObject({ visible: false })
})

it('collapses a named re-approval to a checked substep without duplicating funding or quote stages', () => {
  const resolved = { ...hold, step: 'vault_funded' as const, at: cancelled.at, message: 'New price approved by 2 operators' }
  const funded = { ...resolved, step: 'vault_funded' as const, at: '2026-12-10T18:31:00Z', message: null }
  const firstQuote = { ...funded, step: 'quoted' as const }
  const secondQuote = { ...firstQuote, at: returned.at }
  const timeline = presentTimeline([funded, firstQuote, hold, resolved, secondQuote], {
    [payoutEventKey(hold)]: ['Alice', 'Bob'],
  })
  expect(timeline.stages.filter(({ id }) => id === 'vault_funded')).toHaveLength(1)
  expect(timeline.stages.filter(({ id }) => id === 'quoted')).toMatchObject([
    { state: 'done', requotes: [{ label: 'Re-quoted · approved by Alice, Bob' }] },
  ])
})

it('models cancellation as a stop and the return as the full vault balance', () => {
  const pending = presentTimeline([hold])
  const finished = presentTimeline([hold, cancelled, returned])
  expect(finished.stages.map(({ id }) => id)).toEqual(pending.stages.map(({ id }) => id))
  expect(finished.stages.find(({ id }) => id === 'quoted')?.terminal?.label).toBe('Cancelled by an operator')
  expect(finished.stages.at(-1)?.label).toBe('All USDC returned to the treasury')
  expect(finished.outcome?.label).toBe('Payout cancelled')
  expect(finished.hasPassport).toBe(false)
})

it.each([
  ['replay', true, 'Read-only demo: decisions are disabled.'],
  ['live', false, 'Sign in as an operator to decide.'],
] as const)('shows the reason with disabled actions in %s (token: %s)', async (mode, signedIn, explanation) => {
  const reapprovePayout = vi.fn()
  renderHold({ mode, signedIn, reapprovePayout })
  expect(await screen.findByText(explanation)).toBeVisible()
  expect(screen.getByText(hold.message!)).toBeVisible()
  expect(screen.getByRole('button', { name: 'Approve up to 1,259.26 USDC' })).toBeDisabled()
  expect(screen.getByRole('button', { name: 'Cancel and return funds' })).toBeDisabled()
  expect(reapprovePayout).not.toHaveBeenCalled()
})

it.each([
  ['needs_reapproval'],
  ['vault_funded'],
] as const)('handles a reapproval response in %s and reopens the timeline', async (state) => {
  const reapprovePayout = vi.fn().mockResolvedValue(response(state))
  const setOperatorToken = vi.fn()
  const { subscribe, getPayout } = renderHold({ reapprovePayout, setOperatorToken })
  const user = userEvent.setup()
  if (state === 'vault_funded') {
    subscribe.mockImplementationOnce((_id, onEvent) => {
      onEvent(hold)
      onEvent({ ...hold, step: 'vault_funded', at: cancelled.at, message: 'New price approved by 2 operators' })
      return () => {}
    })
  }
  const approve = await screen.findByRole('button', { name: 'Approve up to 1,259.26 USDC' })
  await screen.findByText('Signed in as Alice')
  await user.click(approve)
  if (state === 'vault_funded') {
    expect(await screen.findByText(/Re-quoted · New quote approved by 2 operators/)).toBeVisible()
    expect(screen.queryByRole('button', { name: 'Approve up to 1,259.26 USDC' })).not.toBeInTheDocument()
    expect(await screen.findByText('Approved. The payout continues with a new quote.')).toBeVisible()
  }
  if (state === 'needs_reapproval') {
    expect(await screen.findByText('You approved at 18:32 UTC. The next approval must come from another operator.')).toHaveAttribute('role', 'status')
    expect(screen.queryByText('One approval recorded. Waiting for another operator.')).not.toBeInTheDocument()
    expect(await screen.findByText('The ceiling holds; a fresh quote is taken when the second approver signs.')).toBeVisible()
    expect(screen.getByRole('button', { name: 'Approve up to 1,259.26 USDC' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Switch operator' })).toHaveClass('bg-primary')
    await user.click(screen.getByRole('button', { name: 'Switch operator' }))
    const signIn = within(await screen.findByRole('dialog', { name: /^(Operator sign-in|Switch from .*)$/ }))
    await user.type(signIn.getByLabelText('Operator token'), 'second-test-operator')
    await user.click(signIn.getByRole('button', { name: 'Switch operator' }))
    expect(await screen.findByText('Bob is signing now')).toHaveAttribute('role', 'status')
    expect(setOperatorToken).toHaveBeenCalledExactlyOnceWith('second-test-operator')
    expect(screen.getByText('Bob is signing now')).toBeVisible()
    expect(screen.getByRole('button', { name: 'Approve up to 1,259.26 USDC' })).toBeEnabled()
  }
  if (state === 'vault_funded') expect(screen.getByText('1,234.57 USDC')).toBeVisible()
  expect(reapprovePayout).toHaveBeenCalledExactlyOnceWith(hold.payoutId, quote)
  expect(subscribe).toHaveBeenCalledTimes(2)
  expect(getPayout.mock.calls.length).toBeGreaterThan(1)
})

it('keeps the approved ceiling and accepts a decision when the new quote is immediately held', async () => {
  const reason = 'Quote exceeds the funded USDC amount'
  const newHold = { ...hold, at: '2026-12-10T18:35:00Z', message: reason }
  const reapprovePayout = vi.fn().mockResolvedValue(response('vault_funded'))
  const { subscribe } = renderHold({ reapprovePayout })
  subscribe.mockImplementationOnce((_id, onEvent, handlers) => {
    onEvent({ ...hold, step: 'vault_funded', at: cancelled.at, message: null })
    onEvent(newHold)
    handlers?.onEnd?.()
    return () => {}
  })

  await screen.findByText('Signed in as Alice')
  const approve = await screen.findByRole('button', { name: 'Approve up to 1,259.26 USDC' })
  act(() => {
    approve.click()
    approve.click()
  })
  expect(reapprovePayout).toHaveBeenCalledOnce()
  expect(await screen.findByText('Approved. The payout continues with a new quote.')).toBeVisible()
  expect(await screen.findByRole('button', { name: 'Approve up to 1,259.26 USDC' })).toBeEnabled()
})

it('requires confirmation, ignores repeated actions while pending and shows the returned funds from SSE', async () => {
  let resolve!: (decision: PayoutDecision) => void
  const cancelPayout = vi.fn(() => new Promise<PayoutDecision>((done) => { resolve = done }))
  const reapprovePayout = vi.fn()
  const { subscribe } = renderHold({ cancelPayout, reapprovePayout })
  subscribe.mockImplementationOnce((_id, onEvent, handlers) => {
    onEvent(hold)
    onEvent(cancelled)
    onEvent(returned)
    handlers?.onEnd?.()
    return () => {}
  })

  const user = userEvent.setup()
  const trigger = await screen.findByRole('button', { name: 'Cancel and return funds' })
  await screen.findByText('Signed in as Alice')
  await user.click(trigger)
  const dialog = within(screen.getByRole('alertdialog', { name: 'Cancel this payout?' }))
  expect(dialog.getByText('All USDC in the payout vault goes back to the treasury. This cannot be undone.')).toBeVisible()
  await user.click(dialog.getByRole('button', { name: 'Keep payout' }))
  expect(cancelPayout).not.toHaveBeenCalled()
  await user.click(trigger)
  const confirmation = within(await screen.findByRole('alertdialog', { name: 'Cancel this payout?' }))
  await user.dblClick(confirmation.getByRole('button', { name: 'Cancel payout' }))
  expect(cancelPayout).toHaveBeenCalledExactlyOnceWith(hold.payoutId, quote)
  expect(screen.getByRole('button', { name: 'Cancelling payout…' })).toBeDisabled()
  await user.click(screen.getByRole('button', { name: 'Approve up to 1,259.26 USDC' }))
  expect(reapprovePayout).not.toHaveBeenCalled()
  await act(async () => resolve(response('cancelled')))
  expect(await screen.findByText('Cancellation recorded.')).toBeVisible()
  expect(screen.getByText('Payout cancelled').querySelector('svg')).toHaveAttribute('aria-hidden', 'true')
  expect(screen.getByText('All USDC returned to the treasury')).toBeVisible()
  expect(screen.queryByRole('link', { name: 'Open payment passport' })).not.toBeInTheDocument()
  expect(subscribe).toHaveBeenCalledTimes(2)
})

it('opens operator sign-in on a 401 and allows the action to retry after sign-in', async () => {
  const reapprovePayout = vi.fn()
    .mockRejectedValueOnce(new ApiResponseError(401, 'Invalid operator'))
    .mockResolvedValueOnce(response('needs_reapproval'))
  renderHold({ reapprovePayout, setOperatorToken: vi.fn() })
  const user = userEvent.setup()
  await user.click(await screen.findByRole('button', { name: 'Approve up to 1,259.26 USDC' }))
  const signIn = within(await screen.findByRole('dialog', { name: /^(Operator sign-in|Switch from .*)$/ }))
  expect(signIn.getByRole('alert')).toHaveTextContent('That token was not accepted.')
  await user.type(signIn.getByLabelText('Operator token'), 'replacement-test-operator')
  await user.click(signIn.getByRole('button', { name: 'Sign in' }))
  expect(await screen.findByText('You approved at 18:32 UTC. The next approval must come from another operator.')).toBeVisible()
  expect(reapprovePayout).toHaveBeenCalledTimes(2)
})

it('refreshes the held quote after a conflict and submits the new identifiers only after another click', async () => {
  const nextQuote = { round: 2, quoteId: 'new-quote' }
  const reapprovePayout = vi.fn()
    .mockImplementationOnce(() => {
      summary.decision = { ...summary.decision!, ...nextQuote, ceilingAfterApprovalUsdc: '1350.0000000' }
      throw new ApiResponseError(409, 'The price changed while this page was open. Review the new quote.')
    })
    .mockResolvedValue(response('needs_reapproval'))
  const { subscribe, summary } = renderHold({ reapprovePayout })
  const user = userEvent.setup()
  await screen.findByText('Signed in as Alice')
  subscribe.mockImplementationOnce((_id, onEvent, handlers) => {
    onEvent({ ...hold, at: cancelled.at })
    handlers?.onEnd?.()
    return () => {}
  })
  await user.click(await screen.findByRole('button', { name: 'Approve up to 1,259.26 USDC' }))
  const refreshed = await screen.findByRole('button', { name: 'Approve up to 1,350.00 USDC' })
  expect(screen.getByText('The price changed while this page was open. Review the new quote.')).toHaveAttribute('role', 'alert')
  expect(reapprovePayout).toHaveBeenCalledExactlyOnceWith(hold.payoutId, quote)
  await user.click(refreshed)
  expect(reapprovePayout).toHaveBeenNthCalledWith(2, hold.payoutId, nextQuote)
})

it.each([
  [503, 'Payout services are not configured on this server.', 1],
  [404, 'Payout not found', 1],
] as const)('reports a %s decision error', async (status, message, subscriptions) => {
  const { subscribe } = renderHold({
    reapprovePayout: vi.fn().mockRejectedValue(new ApiResponseError(status, 'Payout not found')),
  })
  await userEvent.click(await screen.findByRole('button', { name: 'Approve up to 1,259.26 USDC' }))
  expect(await screen.findByText(message)).toHaveAttribute('role', 'alert')
  expect(subscribe).toHaveBeenCalledTimes(subscriptions)
})

it.each([
  ['cancelled', 'Cancelled'],
  ['failed', 'Failed'],
] as const)('renders the %s status from the batch response without subscribing to SSE', async (status, label) => {
  const batch = (await fixturesApi.listBatches())[0]
  const subscribePayout = vi.fn(() => () => {})
  window.history.replaceState(null, '', '/app/batches')
  render(
    <ApiContext.Provider value={{
      ...fixturesApi,
      listBatches: async () => [{ ...batch, status, payoutId: hold.payoutId, rows: [{ ...batch.rows[0], payoutId: hold.payoutId, state: status, outcome: status }] }],
      subscribePayout,
    }}>
      <App />
    </ApiContext.Provider>,
  )
  const table = within(await screen.findByRole('table', { name: 'Batches' }))
  expect(table.getAllByText(label)[0].querySelector('svg')).toHaveAttribute('aria-hidden', 'true')
  expect(table.getByRole('link', { name: /Open payout for/ })).toHaveAttribute('href', '/app/payouts/payout')
  expect(table.queryByRole('link', { name: 'Passport' })).not.toBeInTheDocument()
  expect(subscribePayout).not.toHaveBeenCalled()
})

it.each(['reapprovePayout', 'cancelPayout'] as const)('rejects %s in fixture replay', async (method) => {
  await expect(fixturesApi[method](hold.payoutId, quote)).rejects.toMatchObject({
    status: 403, message: 'Replay mode is read-only.',
  })
})

it.each([['reapprovePayout', 'approve'], ['cancelPayout', 'cancel']] as const)(
  'posts %s with the operator token and preserves HTTP errors',
  async (method, action) => {
    const request = vi.fn()
      .mockResolvedValueOnce(Response.json(response('vault_funded')))
      .mockResolvedValueOnce(Response.json({ detail: 'Not awaiting a decision' }, { status: 409 }))
    vi.stubGlobal('fetch', request)
    httpApi.setOperatorToken('test-operator')
    try {
      await expect(httpApi[method]('payout/1', quote)).resolves.toEqual(response('vault_funded'))
      expect(request).toHaveBeenCalledExactlyOnceWith('/api/payouts/payout%2F1/decision', {
        method: 'POST',
        headers: new Headers({ Authorization: 'Bearer test-operator', 'Content-Type': 'application/json' }),
        body: JSON.stringify({ action, ...quote }),
      })
      await expect(httpApi[method]('payout/1', quote)).rejects.toMatchObject({ status: 409, message: 'Not awaiting a decision' })
    } finally {
      httpApi.setOperatorToken(null)
      vi.unstubAllGlobals()
    }
  },
)
