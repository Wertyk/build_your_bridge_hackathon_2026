import type { Batch, Invoice, Passport, PayoutEvent, PayoutStarted } from './types'

export interface CountersignApi {
  listInvoices(): Promise<Invoice[]>
  getInvoice(id: string): Promise<Invoice>
  approveBatch(id: string): Promise<Batch>
  // The caller reuses the same key when retrying the same payout intent.
  startPayout(batchId: string, idempotencyKey: string): Promise<PayoutStarted>
  subscribePayout(id: string, onEvent: (event: PayoutEvent) => void): () => void
  getPassport(id: string): Promise<Passport>
  passportCsvUrl(id: string): string | undefined
}
