import type { Batch, Invoice, Passport, PayoutStep } from './types'

export interface CountersignApi {
  listInvoices(): Promise<Invoice[]>
  getInvoice(id: string): Promise<Invoice>
  approveBatch(id: string): Promise<Batch>
  // The caller reuses the same key when retrying the same payout intent.
  startPayout(batchId: string, idempotencyKey: string): Promise<{ id: string }>
  subscribePayout(id: string, onEvent: (step: PayoutStep) => void): () => void
  getPassport(id: string): Promise<Passport>
  passportCsvUrl(id: string): string | undefined
}
