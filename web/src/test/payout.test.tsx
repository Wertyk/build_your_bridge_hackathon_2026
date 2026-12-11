import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import App from '@/App'
import type { CountersignApi } from '@/data/api'
import { fixturesApi } from '@/data/fixtures'
import type { PayoutEvent } from '@/data/types'
import { ApiContext } from '@/data/useApi'

const recordedId = '1f2bc02f80dba4e4eb052ac012a6e024657f5d5c3909d642633647dea73c0e47'
const recorded: PayoutEvent[] = []
fixturesApi.subscribePayout(recordedId, (event) => recorded.push(event))()

function renderPayout(api: CountersignApi = fixturesApi, id = recordedId) {
  window.history.replaceState(null, '', `/app/payouts/${encodeURIComponent(id)}`)
  return render(<ApiContext.Provider value={api}><App /></ApiContext.Provider>)
}

function stageRows() {
  return within(screen.getByRole('list', { name: 'Payout stages' })).getAllByRole('listitem')
}

beforeEach(() => {
  window.history.replaceState(null, '', '/app/')
})

describe('Payout timeline at /app/payouts/:id', () => {
  it('marks Batches as the current navigation item on a payout', () => {
    renderPayout()
    const navigation = within(screen.getByRole('navigation', { name: 'Main navigation' }))

    const batches = navigation.getByRole('link', { name: 'Batches' })
    expect(batches).toHaveAttribute('aria-current', 'page')
    expect(batches).toHaveAttribute('data-active')
    expect(batches).toHaveClass('data-active:bg-primary', 'data-active:text-primary-foreground')
    expect(batches).not.toHaveClass('data-active:bg-white/12')
    for (const name of ['Inbox', 'Passports']) {
      expect(navigation.getByRole('link', { name })).not.toHaveAttribute('aria-current')
      expect(navigation.getByRole('link', { name })).not.toHaveAttribute('data-active')
    }
  })

  it('renders all 11 recorded events in arrival order, with separate settlement statuses', async () => {
    renderPayout()

    expect(screen.getByRole('heading', { name: 'Payout timeline', level: 1 })).toBeVisible()
    expect(await screen.findByRole('note', { name: 'Replay mode' })).toBeVisible()
    const stages = stageRows()
    expect(stages.map((stage) => within(stage).getByRole('heading').textContent)).toEqual([
      'Treasury withdrawal requested (Fystack)',
      'Payout vault funded',
      'Gaian quote',
      'Gaian order created',
      'Transaction checked before signing',
      'Signed by the vault',
      'Sent to Stellar',
      'Confirmed on Stellar',
      'Gaian verified the deposit',
      'Paid',
      'Unused USDC returned to the treasury',
    ])
    expect(screen.queryByText('Confirmed by Stellar')).not.toBeInTheDocument()
    expect(stages.map((stage) => stage.querySelector('time')?.dateTime)).toEqual(recorded.map(({ at }) => at))
    expect(stages.at(-1)).toHaveAttribute('aria-current', 'step')
    const statuses = within(screen.getByRole('region', { name: 'Settlement statuses' }))
    expect(statuses.getByText('Stellar payment to Gaian')).toBeVisible()
    expect(statuses.getByText('Confirmed')).toBeVisible()
    expect(statuses.getByText('Gaian payout')).toBeVisible()
    expect(statuses.getByText('Completed')).toBeVisible()
    expect(screen.getByRole('link', { name: 'Open payment passport' })).toHaveAttribute('href', `/app/passports/${recordedId}`)
  })

  it('shows recorded hashes and order IDs, and keeps check values behind Details', () => {
    renderPayout()

    const stages = stageRows()
    for (const [index, { txHash, orderId }] of recorded.entries()) {
      const stage = within(stages[index])
      if (txHash && [1, 7, 10].includes(index)) {
        const tx = stage.getByRole('link', { name: txHash })
        expect(tx).toHaveAttribute('href', `https://stellar.expert/explorer/testnet/tx/${txHash}`)
        expect(tx).toHaveAttribute('target', '_blank')
        expect(tx).toHaveAttribute('rel', 'noopener noreferrer')
        expect(tx).not.toHaveTextContent(txHash)
      }
      if (index === 8 || index === 9) expect(stage.getByText('Same transaction')).toBeVisible()
      if (index === 3 && orderId) expect(stage.getByText(orderId)).toBeVisible()
    }

    const xdr = within(stages[4])
    const checks = recorded[4].xdrChecks!
    expect(screen.getAllByText(recorded[3].orderId!)).toHaveLength(1)
    expect(screen.getAllByRole('link', { name: recorded[7].txHash! })).toHaveLength(1)
    expect(within(screen.getByRole('list', { name: 'Payout stages' })).getAllByText('Done')).toHaveLength(11)
    const checklist = xdr.getByText('10 of 10 checks passed').closest('details')!
    expect(checklist.open).toBe(false)
    fireEvent.click(checklist.querySelector('summary')!)
    expect(checklist.open).toBe(true)
    expect(xdr.getAllByText('passed')).toHaveLength(10)
    expect(xdr.getAllByRole('term').slice(0, 10).map((term) => term.textContent)).toEqual([
      'Network is the expected Stellar network',
      'Exactly one operation',
      'Operation is a payment',
      'Paid from the payout vault',
      'Paid to the Gaian deposit address from the order',
      'Asset is USDC from the expected issuer',
      'Amount equals the order amount',
      'Memo is text',
      'Memo equals the order memo',
      'Expires no later than the order',
    ])
    const destination = checks.find(({ name }) => name === 'destination')!
    const details = xdr.getByText('Details').closest('details')!
    expect(details.open).toBe(false)
    fireEvent.click(details.querySelector('summary')!)
    expect(details.open).toBe(true)
    for (const { name } of checks) expect(xdr.getByText(name)).toHaveClass('font-mono')
    expect(xdr.getAllByText(String(destination.actual))).toHaveLength(2)
    expect(xdr.getAllByText('Expected')).toHaveLength(10)
    expect(xdr.getAllByText('Actual')).toHaveLength(10)
    fireEvent.click(details.querySelector('summary')!)
    expect(details.open).toBe(false)
  })

  it('opens the guard checklist on a failed check and keeps raw values behind Details', () => {
    const event = recorded[4]
    renderPayout({
      ...fixturesApi,
      subscribePayout(_id, onEvent) {
        onEvent({ ...event, step: 'failed', xdrChecks: [{ ...event.xdrChecks![0], ok: false }] })
        return () => {}
      },
    })
    const summary = screen.getByText('0 of 1 checks passed · failed checks')
    expect(summary.closest('details')).toHaveAttribute('open')
    const region = within(screen.getByRole('region', { name: 'XDR guard checklist' }))
    expect(region.getByText('failed')).toBeVisible()
    expect(region.getByText('Details').closest('details')).not.toHaveAttribute('open')
  })

  it('falls back to the source name for an unknown XDR check', () => {
    const event = recorded[4]
    renderPayout({
      ...fixturesApi,
      subscribePayout(_id, onEvent) {
        onEvent({ ...event, xdrChecks: [{ ...event.xdrChecks![0], name: 'future_check' }] })
        return () => {}
      },
    })

    const checks = within(screen.getByRole('region', { name: 'XDR guard checklist' }))
    expect(checks.getAllByRole('term')[0]).toHaveTextContent('future_check')
    fireEvent.click(checks.getByText('1 of 1 checks passed').closest('summary')!)
    expect(checks.getByText('passed')).toBeVisible()
  })

  it('updates Stellar and Gaian independently and links the passport on completion', async () => {
    let send!: (event: PayoutEvent) => void
    renderPayout({
      ...fixturesApi,
      getPayout: async () => { throw new Error('test has only stream events') },
      subscribePayout(_id, onEvent) {
        send = onEvent
        return () => {}
      },
    })

    act(() => send(recorded[7]))
    const statuses = within(screen.getByRole('region', { name: 'Settlement statuses' }))
    expect(statuses.getByText('Confirmed')).toBeVisible()
    expect(statuses.getByText('Awaiting deposit')).toBeVisible()
    expect(stageRows().filter((stage) => stage.querySelector('time'))).toHaveLength(1)
    expect(screen.queryByRole('link', { name: 'Open payment passport' })).not.toBeInTheDocument()

    act(() => send(recorded[9]))
    expect(statuses.getByText('Confirmed')).toBeVisible()
    expect(statuses.getByText('Completed')).toBeVisible()
    expect(await screen.findByRole('link', { name: 'Open payment passport' })).toBeVisible()
  })

  it.each([
    {
      label: 'provider retry',
      history: recorded.slice(0, 2),
      message: 'Provider connection interrupted. Retrying the payout.',
      stageLabel: 'Payout vault funded',
    },
    {
      label: 'quote expiry',
      history: recorded.slice(0, 3),
      message: 'Quote expired. Requesting a new price.',
      stageLabel: 'Gaian quote',
    },
  ])('shows the $label notice until the next quote on an open stream', async ({ history, message, stageLabel }) => {
    const notice: PayoutEvent = { ...recorded[1], at: '2026-12-10T18:34:01Z', message }
    const quote: PayoutEvent = { ...recorded[2], at: '2026-12-10T18:34:10Z' }
    let send!: (event: PayoutEvent) => void
    renderPayout({
      ...fixturesApi,
      async getMeta() { return { ...await fixturesApi.getMeta(), mode: 'live' } },
      async getPayout(id) {
        return { ...await fixturesApi.getPayout(id), state: 'vault_funded', outcome: null, paidAt: null }
      },
      subscribePayout(_id, onEvent) {
        send = onEvent
        for (const event of history) onEvent(event)
        return () => {}
      },
    })

    await act(async () => send(notice))

    const stage = screen.getByRole('heading', { name: stageLabel }).closest('li')!
    const noticeText = within(stage).getByText(message)
    expect(noticeText).toBeVisible()
    const noticeRow = noticeText.closest('p')!
    expect(noticeRow.querySelector('svg')).toHaveAttribute('aria-hidden', 'true')
    expect(noticeRow.querySelector('time')).toHaveAttribute('datetime', notice.at)
    expect(noticeRow.querySelector('time')).toHaveTextContent('18:34:01 UTC')
    // The notice repeats the vault_funded step; the stage keeps the time it was funded.
    const funded = screen.getByRole('heading', { name: 'Payout vault funded' }).closest('li')!
    expect(within(funded).getAllByText(/UTC/)[0]).toHaveAttribute('datetime', recorded[1].at)
    expect(screen.queryByRole('button', { name: 'Reconnect' })).not.toBeInTheDocument()

    await act(async () => send(quote))

    expect(screen.queryByText(message)).not.toBeInTheDocument()
    const quoteStage = screen.getByRole('heading', { name: 'Gaian quote' }).closest('li')!
    expect(quoteStage).toHaveAttribute('aria-current', 'step')
    expect(within(quoteStage).getByText('Done')).toBeVisible()
    expect(quoteStage.querySelector('time')).toHaveAttribute('datetime', quote.at)
  })

  it('keeps events through a subscription retry, deduplicates replay and unsubscribes', async () => {
    const unsubscribe = vi.fn()
    let firstEvent!: (event: PayoutEvent) => void
    let firstHandlers!: Parameters<CountersignApi['subscribePayout']>[2]
    const subscribePayout = vi.fn<CountersignApi['subscribePayout']>()
      .mockImplementationOnce((_id, onEvent, handlers) => {
        firstEvent = onEvent
        firstHandlers = handlers
        return unsubscribe
      })
      .mockImplementationOnce(() => { throw new Error('test transport error') })
      .mockImplementation((_id, onEvent) => {
        for (const event of recorded) onEvent(event)
        return unsubscribe
      })
    const { unmount } = renderPayout({ ...fixturesApi, subscribePayout })
    expect(screen.getByRole('status')).toHaveTextContent('Waiting for the first status')
    expect(stageRows().every((row) => row.querySelector('time') === null)).toBe(true)
    expect(screen.queryByRole('button', { name: 'Reconnect' })).not.toBeInTheDocument()

    act(() => {
      firstEvent(recorded[1])
      firstEvent(recorded[0])
    })
    expect(stageRows()[0].querySelector('time')).toHaveAttribute('datetime', recorded[0].at)
    expect(stageRows()[0]).toHaveAttribute('aria-current', 'step')
    expect(screen.queryByRole('button', { name: 'Reconnect' })).not.toBeInTheDocument()

    act(() => firstHandlers?.onError?.({ retrying: false }))
    fireEvent.click(await screen.findByRole('button', { name: 'Reconnect' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not connect to payout updates')
    expect(stageRows()[0]).toHaveAttribute('aria-current', 'step')

    fireEvent.click(screen.getByRole('button', { name: 'Reconnect' }))
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Reconnect' })).not.toBeInTheDocument()
    expect(stageRows().map((row) => row.querySelector('time')?.dateTime)).toEqual([
      ...recorded.map(({ at }) => at),
    ])
    expect(subscribePayout.mock.calls.map(([id]) => id)).toEqual([recordedId, recordedId, recordedId])

    act(() => firstEvent({ ...recorded[0], step: 'failed', message: 'Late event from closed connection' }))
    expect(screen.queryByText('Late event from closed connection')).not.toBeInTheDocument()
    unmount()
    expect(unsubscribe).toHaveBeenCalledTimes(2)
  })

  it.each(['failed', 'expired'] as const)('shows a %s event with its message and stops the pending path', (step) => {
    const failed: PayoutEvent = {
      ...recorded[3], step, gaianStatus: step, message: 'Test fixture: Gaian order did not settle',
    }
    renderPayout({
      ...fixturesApi,
      subscribePayout(_id, onEvent) {
        onEvent(recorded[3])
        onEvent(failed)
        return () => {}
      },
    })

    const stopped = stageRows()[3]
    expect(stopped).toHaveAttribute('aria-current', 'step')
    expect(stopped).toHaveTextContent(failed.message!)
    expect(stopped).toHaveTextContent('Gaian order created')
    expect(stageRows()).toHaveLength(11)
    expect(screen.queryByRole('link', { name: 'Open payment passport' })).not.toBeInTheDocument()
  })

  it('shows the empty state when the recorded adapter has no events for the payout', async () => {
    renderPayout(fixturesApi, 'unknown/payout')
    expect(await screen.findByText('No payout events were recorded for this payout.')).toHaveAttribute('role', 'status')
    expect(stageRows()).toHaveLength(11)
  })

  it('reports a transport retry, then a fatal error, from the stream signals', async () => {
    let signals!: Parameters<CountersignApi['subscribePayout']>[2]
    renderPayout({
      ...fixturesApi,
      subscribePayout(_id, onEvent, handlers) {
        signals = handlers
        onEvent(recorded[0])
        return () => {}
      },
    })

    act(() => signals?.onError?.({ retrying: true }))
    expect(await screen.findByText('Status unavailable. Retrying…')).toHaveAttribute('role', 'status')
    expect(screen.getByRole('button', { name: 'Reconnect' })).toBeVisible()
    expect(stageRows()[0].querySelector('time')).toHaveAttribute('datetime', recorded[0].at)

    act(() => signals?.onError?.({ retrying: false }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not connect to payout updates')
    expect(screen.queryByText('Status unavailable. Retrying…')).not.toBeInTheDocument()
  })

  it('offers no reconnect once a live stream has ended', async () => {
    renderPayout({
      ...fixturesApi,
      getMeta: async () => ({ ...await fixturesApi.getMeta(), mode: 'live' }),
      subscribePayout(_id, onEvent, handlers) {
        onEvent(recorded[3])
        handlers?.onEnd?.()
        return () => {}
      },
    })

    await waitFor(() => expect(screen.queryByRole('button', { name: 'Reconnect' })).not.toBeInTheDocument())
    expect(screen.queryByRole('status')).not.toBeInTheDocument()
    expect(stageRows()[3]).toHaveTextContent('Gaian order created')
  })
})
