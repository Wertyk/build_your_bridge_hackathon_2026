import { expect, it, vi } from 'vitest'
import { fixturesApi } from '@/data/fixtures'

it('provides an empty, read-only data source before recorded fixtures arrive', async () => {
  await expect(fixturesApi.listInvoices()).resolves.toEqual([])
  await expect(fixturesApi.getInvoice('missing')).rejects.toThrow('missing')
  await expect(fixturesApi.getPassport('missing')).rejects.toThrow('missing')
  await expect(fixturesApi.approveBatch('batch')).rejects.toThrow('read-only')
  await expect(fixturesApi.startPayout('batch', 'attempt-1')).rejects.toThrow('read-only')
  expect(fixturesApi.passportCsvUrl('missing')).toBeUndefined()
  const onEvent = vi.fn()
  fixturesApi.subscribePayout('missing', onEvent)()
  expect(onEvent).not.toHaveBeenCalled()
})
