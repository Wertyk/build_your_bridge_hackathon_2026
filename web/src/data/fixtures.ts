import { ApiResponseError, type CountersignApi } from './api'
import { fixtureData } from './fixture-data'

export const fixturesApi: CountersignApi = {
  setOperatorToken() {
    throw new Error('The fixtures data source is read-only')
  },
  hasOperatorToken() {
    return false
  },
  async getOperator() {
    throw new ApiResponseError(401, 'Replay has no signed-in operator.')
  },
  async getMeta() {
    return fixtureData.meta
  },
  async listSuppliers() {
    return [...fixtureData.suppliers]
  },
  async listInvoices() {
    return [...fixtureData.invoices]
  },
  async getInvoice(id) {
    const invoice = fixtureData.invoices.find((invoice) => invoice.id === id)
    if (!invoice) throw new Error(`Invoice fixture ${id} was not found`)
    return invoice
  },
  async uploadInvoice() {
    throw new Error('The fixtures data source is read-only')
  },
  async createBatch(invoiceIds) {
    // Read-only: only the recorded batch exists, so creating returns it when the invoice set matches.
    const wanted = [...invoiceIds].sort().join(',')
    const batch = [...fixtureData.batches.values()].find(
      (candidate) => [...candidate.invoiceIds].sort().join(',') === wanted,
    )
    if (!batch) throw new Error('The fixtures data source has no recorded batch for these invoices')
    return batch
  },
  async listBatches() {
    return [...fixtureData.batchList]
  },
  async getBatch(id) {
    const batch = fixtureData.batches.get(id)
    if (!batch) throw new Error(`Batch fixture ${id} was not found`)
    return batch
  },
  async approveBatch() {
    throw new Error('The fixtures data source is read-only')
  },
  async startPayout() {
    throw new Error('The fixtures data source is read-only')
  },
  async reapprovePayout() {
    throw new ApiResponseError(403, 'Replay mode is read-only.')
  },
  async cancelPayout() {
    throw new ApiResponseError(403, 'Replay mode is read-only.')
  },
  subscribePayout(id, onEvent, handlers = {}) {
    // The recording is complete, so the stream ends right after its last event.
    for (const event of fixtureData.payoutEvents.get(id) ?? []) {
      onEvent(event)
    }
    handlers.onEnd?.()
    return () => {}
  },
  async getPayout(id) {
    if (fixtureData.payoutSummary.id !== id) throw new ApiResponseError(404, 'Payout fixture was not found.')
    return fixtureData.payoutSummary
  },
  async listPassports() {
    return [...fixtureData.passportList]
  },
  async getPassport(id) {
    const entry = fixtureData.passports.get(id)
    if (!entry) throw new ApiResponseError(404, `Passport fixture ${id} was not found`)
    return entry.passport
  },
  passportCsvUrl(id) {
    return fixtureData.passports.get(id)?.csvUrl
  },
}
