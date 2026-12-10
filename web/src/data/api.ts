import type { Batch, Invoice, Passport, PayoutEvent, PayoutStarted } from './types'

export interface CountersignApi {
  listInvoices(): Promise<Invoice[]>
  getInvoice(id: string): Promise<Invoice>
  /** Group invoices that passed verification into a batch awaiting approval. */
  createBatch(invoiceIds: string[]): Promise<Batch>
  getBatch(id: string): Promise<Batch>
  approveBatch(id: string): Promise<Batch>
  // The caller reuses the same key when retrying the same payout intent.
  startPayout(batchId: string, idempotencyKey: string): Promise<PayoutStarted>
  subscribePayout(id: string, onEvent: (event: PayoutEvent) => void): () => void
  getPassport(id: string): Promise<Passport>
  passportCsvUrl(id: string): string | undefined
}
