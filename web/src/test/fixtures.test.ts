import { expect, it, vi } from 'vitest'
import { fixturesApi } from '@/data/fixtures'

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
  await expect(fixturesApi.approveBatch('batch')).rejects.toThrow('read-only')
  await expect(fixturesApi.startPayout('batch', 'attempt-1')).rejects.toThrow('read-only')
  expect(fixturesApi.passportCsvUrl('missing')).toBeUndefined()
  const onEvent = vi.fn()
  fixturesApi.subscribePayout('missing', onEvent)()
  expect(onEvent).not.toHaveBeenCalled()
})
