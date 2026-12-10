import { expect, it, vi } from 'vitest'
import { fixturesApi } from '@/data/fixtures'
import type { PayoutEvent } from '@/data/types'

const RECORDED_PAYOUT = '1f2bc02f80dba4e4eb052ac012a6e024657f5d5c3909d642633647dea73c0e47'

it('serves the recorded demo invoices and stays read-only', async () => {
  const invoices = await fixturesApi.listInvoices()
  expect(invoices.map((invoice) => [invoice.id, invoice.vop.outcome])).toEqual([
    ['match', 'MATCH'],
    ['new_payee', 'NEW_PAYEE'],
    ['details_changed', 'DETAILS_CHANGED'],
  ])
  await expect(fixturesApi.getInvoice('details_changed')).resolves.toMatchObject({
    invoiceNumber: 'INV-2026-0421',
  })
  await expect(fixturesApi.getInvoice('missing')).rejects.toThrow('missing')
  await expect(fixturesApi.getPassport('missing')).rejects.toThrow('missing')
  expect(fixturesApi.hasOperatorToken()).toBe(false)
  expect(() => fixturesApi.setOperatorToken('test-operator')).toThrow('read-only')
  await expect(fixturesApi.uploadInvoice({ file: new File([], 'invoice.pdf') })).rejects.toThrow('read-only')
  await expect(fixturesApi.approveBatch('batch')).rejects.toThrow('read-only')
  await expect(fixturesApi.startPayout('batch', 'attempt-1')).rejects.toThrow('read-only')
  expect(fixturesApi.passportCsvUrl('missing')).toBeUndefined()
  const onEvent = vi.fn()
  const onEnd = vi.fn()
  fixturesApi.subscribePayout('missing', onEvent, { onEnd })()
  expect(onEvent).not.toHaveBeenCalled()
  expect(onEnd).toHaveBeenCalledOnce()
})

it('serves the recorded batch before approval and finds it by its invoices', async () => {
  const batch = await fixturesApi.getBatch('batch-match')
  expect(batch).toMatchObject({ status: 'awaiting_approval', approvals: [], payoutId: null, requiredApprovals: 1 })
  await expect(fixturesApi.createBatch(['match'])).resolves.toBe(batch)
  await expect(fixturesApi.createBatch(['new_payee'])).rejects.toThrow('no recorded batch')
  await expect(fixturesApi.getBatch('missing')).rejects.toThrow('missing')
})

it('replays the recorded payout steps in order and serves its passport', async () => {
  const events: PayoutEvent[] = []
  let eventsAtEnd = -1
  fixturesApi.subscribePayout(RECORDED_PAYOUT, (event) => events.push(event), {
    onEnd: () => {
      eventsAtEnd = events.length
    },
  })
  expect(eventsAtEnd).toBe(11)
  expect(events.map((event) => event.step)).toEqual([
    'withdrawal_requested',
    'vault_funded',
    'quoted',
    'ordered',
    'xdr_verified',
    'signed',
    'submitted',
    'submitted',
    'gaian_verified',
    'completed',
    'remainder_returned',
  ])
  expect(events.find((event) => event.step === 'xdr_verified')?.xdrChecks).toHaveLength(10)
  await expect(fixturesApi.getPassport(RECORDED_PAYOUT)).resolves.toMatchObject({
    fiatCurrency: 'VND',
    usdcAmount: '95.8447980',
  })
})
