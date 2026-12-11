import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it, vi } from 'vitest'

import App from '@/App'
import { ApiResponseError, type CountersignApi } from '@/data/api'
import { fixturesApi } from '@/data/fixtures'
import { httpApi } from '@/data/http'
import type { PayoutDecision, PayoutEvent } from '@/data/types'
import { ApiContext } from '@/data/useApi'
import { decisionView, presentTimeline } from '@/features/payout/model'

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

const cancelled: PayoutEvent = { ...hold, step: 'cancelled', message: null, at: '2026-12-10T18:33:00Z' }
const returned: PayoutEvent = { ...cancelled, step: 'remainder_returned', at: '2026-12-10T18:33:01Z' }
const response = (state: PayoutDecision['state']): PayoutDecision =>
  ({ id: hold.payoutId, state, ceilingUsdc: '1234.5600001' })

function renderHold({ mode = 'live', signedIn = true, ...overrides }: Partial<CountersignApi> & {
  mode?: 'live' | 'replay'
  signedIn?: boolean
} = {}) {
  window.history.replaceState(null, '', '/app/payouts/payout')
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
      subscribePayout,
      ...overrides,
    }}>
      <App />
    </ApiContext.Provider>,
  )
  return subscribePayout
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

it('models cancellation as a stop and the return as the full vault balance', () => {
  expect(presentTimeline([hold, cancelled]).stages.map(({ label }) => label)).toEqual([
    'Waiting for an operator decision', 'Cancelled by an operator',
  ])
  expect(presentTimeline([hold, cancelled, returned])).toMatchObject({
    outcome: { label: 'Payout cancelled', tone: 'danger' },
    hasPassport: false,
    stages: [expect.anything(), expect.anything(), { label: 'All USDC returned to the treasury' }],
  })
})

it.each([
  ['replay', true, 'Read-only demo: decisions are disabled.'],
  ['live', false, 'Sign in as an operator to decide.'],
] as const)('shows the reason with disabled actions in %s (token: %s)', async (mode, signedIn, explanation) => {
  const reapprovePayout = vi.fn()
  renderHold({ mode, signedIn, reapprovePayout })
  expect(await screen.findByText(explanation)).toBeVisible()
  expect(screen.getByText(hold.message!)).toBeVisible()
  expect(screen.getByRole('button', { name: 'Approve new price' })).toBeDisabled()
  expect(screen.getByRole('button', { name: 'Cancel and return funds' })).toBeDisabled()
  expect(reapprovePayout).not.toHaveBeenCalled()
})

it.each([
  ['needs_reapproval', 'One approval recorded. Waiting for another operator.'],
  ['vault_funded', 'Approved. The payout continues with a new quote.'],
] as const)('handles a reapproval response in %s and reopens the timeline', async (state, feedback) => {
  const reapprovePayout = vi.fn().mockResolvedValue(response(state))
  const setOperatorToken = vi.fn()
  const subscribe = renderHold({ reapprovePayout, setOperatorToken })
  const user = userEvent.setup()
  if (state === 'vault_funded') {
    subscribe.mockImplementationOnce((_id, onEvent) => {
      onEvent(hold)
      onEvent({ ...hold, step: 'vault_funded', at: cancelled.at, message: null })
      return () => {}
    })
  }
  await user.click(await screen.findByRole('button', { name: 'Approve new price' }))
  if (state === 'vault_funded') {
    expect(await screen.findByRole('heading', { name: 'Payout vault funded' })).toBeVisible()
    expect(screen.queryByRole('button', { name: 'Approve new price' })).not.toBeInTheDocument()
  }
  expect(await screen.findByText(feedback)).toBeVisible()
  if (state === 'needs_reapproval') {
    await user.click(screen.getByRole('button', { name: 'Switch operator' }))
    const signIn = within(await screen.findByRole('dialog', { name: 'Operator sign-in' }))
    await user.type(signIn.getByLabelText('Operator token'), 'second-test-operator')
    await user.click(signIn.getByRole('button', { name: 'Sign in' }))
    expect(setOperatorToken).toHaveBeenCalledExactlyOnceWith('second-test-operator')
    expect(screen.getByText(feedback)).toBeVisible()
    expect(screen.getByRole('button', { name: 'Approve new price' })).toBeEnabled()
  }
  expect(screen.getByText('1,234.5600001 USDC')).toBeVisible()
  expect(reapprovePayout).toHaveBeenCalledExactlyOnceWith(hold.payoutId)
  expect(subscribe).toHaveBeenCalledTimes(2)
  expect(screen.getAllByText('Waiting for an operator decision')).toHaveLength(1)
})

it('keeps the approved ceiling and accepts a decision when the new quote is immediately held', async () => {
  const reason = 'Quote exceeds the funded USDC amount'
  const newHold = { ...hold, at: '2026-12-10T18:35:00Z', message: reason }
  const reapprovePayout = vi.fn().mockResolvedValue(response('vault_funded'))
  const subscribe = renderHold({ reapprovePayout })
  subscribe.mockImplementationOnce((_id, onEvent, handlers) => {
    onEvent({ ...hold, step: 'vault_funded', at: cancelled.at, message: null })
    onEvent(newHold)
    handlers?.onEnd?.()
    return () => {}
  })

  const approve = await screen.findByRole('button', { name: 'Approve new price' })
  act(() => {
    approve.click()
    approve.click()
  })
  expect(reapprovePayout).toHaveBeenCalledOnce()
  expect(await screen.findByText(reason)).toBeVisible()
  expect(screen.getByText('Approved. The payout continues with a new quote.')).toBeVisible()
  expect(screen.getByText('1,234.5600001 USDC')).toBeVisible()
  expect(screen.getByRole('button', { name: 'Approve new price' })).toBeEnabled()
})

it('requires confirmation, ignores repeated actions while pending and shows the returned funds from SSE', async () => {
  let resolve!: (decision: PayoutDecision) => void
  const cancelPayout = vi.fn(() => new Promise<PayoutDecision>((done) => { resolve = done }))
  const reapprovePayout = vi.fn()
  const subscribe = renderHold({ cancelPayout, reapprovePayout })
  subscribe.mockImplementationOnce((_id, onEvent, handlers) => {
    onEvent(hold)
    onEvent(cancelled)
    onEvent(returned)
    handlers?.onEnd?.()
    return () => {}
  })

  const user = userEvent.setup()
  const trigger = await screen.findByRole('button', { name: 'Cancel and return funds' })
  await user.click(trigger)
  const dialog = within(screen.getByRole('alertdialog', { name: 'Cancel this payout?' }))
  expect(dialog.getByText('All USDC in the payout vault goes back to the treasury. This cannot be undone.')).toBeVisible()
  await user.click(dialog.getByRole('button', { name: 'Keep payout' }))
  expect(cancelPayout).not.toHaveBeenCalled()
  await user.click(trigger)
  const confirmation = within(await screen.findByRole('alertdialog', { name: 'Cancel this payout?' }))
  await user.dblClick(confirmation.getByRole('button', { name: 'Cancel payout' }))
  expect(cancelPayout).toHaveBeenCalledExactlyOnceWith(hold.payoutId)
  expect(screen.getByRole('button', { name: 'Cancelling payout…' })).toBeDisabled()
  await user.click(screen.getByRole('button', { name: 'Approve new price' }))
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
  await user.click(await screen.findByRole('button', { name: 'Approve new price' }))
  const signIn = within(await screen.findByRole('dialog', { name: 'Operator sign-in' }))
  expect(signIn.getByRole('alert')).toHaveTextContent('Sign in again with a valid operator token.')
  await user.type(signIn.getByLabelText('Operator token'), 'replacement-test-operator')
  await user.click(signIn.getByRole('button', { name: 'Sign in' }))
  expect(await screen.findByText('One approval recorded. Waiting for another operator.')).toBeVisible()
  expect(reapprovePayout).toHaveBeenCalledTimes(2)
})

it.each([
  [409, 'This payout is no longer waiting for a decision. The timeline shows its current step.', 2],
  [503, 'Payout services are not configured on this server.', 1],
  [404, 'Payout not found', 1],
] as const)('reports a %s decision error', async (status, message, subscriptions) => {
  const subscribe = renderHold({
    reapprovePayout: vi.fn().mockRejectedValue(new ApiResponseError(status, 'Payout not found')),
  })
  await userEvent.click(await screen.findByRole('button', { name: 'Approve new price' }))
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
      listBatches: async () => [{ ...batch, status, payoutId: hold.payoutId }],
      subscribePayout,
    }}>
      <App />
    </ApiContext.Provider>,
  )
  const table = within(await screen.findByRole('table', { name: 'Batches' }))
  expect((await table.findByText(label)).querySelector('svg')).toHaveAttribute('aria-hidden', 'true')
  expect(table.getByRole('link', { name: 'Payout timeline' })).toHaveAttribute('href', '/app/payouts/payout')
  expect(table.queryByRole('link', { name: 'Passport' })).not.toBeInTheDocument()
  expect(subscribePayout).not.toHaveBeenCalled()
})

it.each(['reapprovePayout', 'cancelPayout'] as const)('rejects %s in fixture replay', async (method) => {
  await expect(fixturesApi[method](hold.payoutId)).rejects.toMatchObject({
    status: 403, message: 'Replay mode is read-only.',
  })
})

it.each([['reapprovePayout', 'reapprove'], ['cancelPayout', 'cancel']] as const)(
  'posts %s with the operator token and preserves HTTP errors',
  async (method, endpoint) => {
    const request = vi.fn()
      .mockResolvedValueOnce(Response.json(response('vault_funded')))
      .mockResolvedValueOnce(Response.json({ detail: 'Not awaiting a decision' }, { status: 409 }))
    vi.stubGlobal('fetch', request)
    httpApi.setOperatorToken('test-operator')
    try {
      await expect(httpApi[method]('payout/1')).resolves.toEqual(response('vault_funded'))
      expect(request).toHaveBeenCalledExactlyOnceWith(`/api/payouts/payout%2F1/${endpoint}`, {
        method: 'POST', headers: new Headers({ Authorization: 'Bearer test-operator' }),
      })
      await expect(httpApi[method]('payout/1')).rejects.toMatchObject({ status: 409, message: 'Not awaiting a decision' })
    } finally {
      httpApi.setOperatorToken(null)
      vi.unstubAllGlobals()
    }
  },
)
