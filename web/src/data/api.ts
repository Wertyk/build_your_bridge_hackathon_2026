import type { ApiMeta, Batch, DecisionQuote, Invoice, InvoiceUpload, OperatorIdentity, Passport, PassportSummary, PayoutDecision, PayoutEvent, PayoutStarted, PayoutSummary, SupplierName } from './types'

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
  setOperatorToken(token: string | null): void
  hasOperatorToken(): boolean
  getOperator(token?: string): Promise<OperatorIdentity>
  getMeta(): Promise<ApiMeta>
  listSuppliers(): Promise<SupplierName[]>
  listInvoices(): Promise<Invoice[]>
  getInvoice(id: string): Promise<Invoice>
  uploadInvoice(upload: InvoiceUpload): Promise<Invoice>
  /** Group invoices that passed verification into a batch awaiting approval. */
  createBatch(invoiceIds: string[]): Promise<Batch>
  listBatches(): Promise<Batch[]>
  getBatch(id: string): Promise<Batch>
  approveBatch(id: string): Promise<Batch>
  // The caller reuses the same key when retrying the same payout intent.
  startPayout(batchId: string, idempotencyKey: string): Promise<PayoutStarted>
  reapprovePayout(id: string, quote: DecisionQuote): Promise<PayoutDecision>
  cancelPayout(id: string, quote: DecisionQuote): Promise<PayoutDecision>
  subscribePayout(
    id: string,
    onEvent: (event: PayoutEvent) => void,
    handlers?: PayoutStreamHandlers,
  ): () => void
  getPayout(id: string): Promise<PayoutSummary>
  listPassports(): Promise<PassportSummary[]>
  getPassport(id: string): Promise<Passport>
  passportCsvUrl(id: string): string | undefined
}

export function getPayoutKey(batchId: string): string {
  const storageKey = `countersign.payout-key.${batchId}`
  const saved = sessionStorage.getItem(storageKey)
  if (saved) return saved

  const key = crypto.randomUUID()
  sessionStorage.setItem(storageKey, key)
  return key
}
