import type { ApiMeta, Batch, Invoice, Passport, PayoutEvent, PayoutStarted } from './types'

export class ApiResponseError extends Error {
  readonly status: number

  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

export interface PayoutStreamHandlers {
  /** The source has no more events for this payout and has closed the stream. */
  onEnd?: () => void
  /** The stream failed. `retrying` is true while the transport reconnects by itself. */
  onError?: (error: { retrying: boolean }) => void
}

export interface CountersignApi {
  getMeta(): Promise<ApiMeta>
  listInvoices(): Promise<Invoice[]>
  getInvoice(id: string): Promise<Invoice>
  /** Group invoices that passed verification into a batch awaiting approval. */
  createBatch(invoiceIds: string[]): Promise<Batch>
  listBatches(): Promise<Batch[]>
  getBatch(id: string): Promise<Batch>
  approveBatch(id: string): Promise<Batch>
  // The caller reuses the same key when retrying the same payout intent.
  startPayout(batchId: string, idempotencyKey: string): Promise<PayoutStarted>
  subscribePayout(
    id: string,
    onEvent: (event: PayoutEvent) => void,
    handlers?: PayoutStreamHandlers,
  ): () => void
  getPassport(id: string): Promise<Passport>
  passportCsvUrl(id: string): string | undefined
}
