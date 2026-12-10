import type { CountersignApi } from './api'
import { fixtureData } from './fixture-data'

export const fixturesApi: CountersignApi = {
  async listInvoices() {
    return [...fixtureData.invoices]
  },
  async getInvoice(id) {
    const invoice = fixtureData.invoices.find((invoice) => invoice.id === id)
    if (!invoice) throw new Error(`Invoice fixture ${id} was not found`)
    return invoice
  },
  async approveBatch() {
    throw new Error('The fixtures data source is read-only')
  },
  async startPayout() {
    throw new Error('The fixtures data source is read-only')
  },
  subscribePayout(id, onEvent) {
    for (const event of fixtureData.payoutEvents.get(id) ?? []) {
      onEvent(event)
    }
    return () => {}
  },
  async getPassport(id) {
    const entry = fixtureData.passports.get(id)
    if (!entry) throw new Error(`Passport fixture ${id} was not found`)
    return entry.passport
  },
  passportCsvUrl(id) {
    return fixtureData.passports.get(id)?.csvUrl
  },
}
