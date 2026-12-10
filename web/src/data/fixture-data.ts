import type { Batch, Invoice, Passport, PayoutEvent } from './types'
// Built by countersign/scripts/build_api_fixtures.py from recorded Gaian sandbox responses and the live testnet run
// (TASK-15); provenance of every field: countersign/tests/fixtures/api/README.md. The backend validates each file
// against its DTO (tests/adapters/test_api_fixtures.py).
import recordedBatchAwaiting from '../../../tests/fixtures/api/batch-awaiting-approval.json'
import recordedBatchPaid from '../../../tests/fixtures/api/batch.json'
import recordedInvoices from '../../../tests/fixtures/api/invoices.json'
import recordedPassport from '../../../tests/fixtures/api/passport.json'
import recordedPayoutEvents from '../../../tests/fixtures/api/payout-events.json'

const passport = recordedPassport as Passport
const payoutEvents = recordedPayoutEvents as PayoutEvent[]

export const fixtureData: {
  invoices: readonly Invoice[]
  /** The recorded batch before approval, keyed by id: what the approval screen opens. */
  batches: ReadonlyMap<string, Batch>
  /** The same recorded batch after its payout completed. */
  paidBatches: ReadonlyMap<string, Batch>
  payoutEvents: ReadonlyMap<string, readonly PayoutEvent[]>
  passports: ReadonlyMap<string, { passport: Passport; csvUrl?: string }>
} = {
  invoices: recordedInvoices as Invoice[],
  batches: new Map([[recordedBatchAwaiting.id, recordedBatchAwaiting as Batch]]),
  paidBatches: new Map([[recordedBatchPaid.id, recordedBatchPaid as Batch]]),
  payoutEvents: new Map([[payoutEvents[0].payoutId, payoutEvents]]),
  passports: new Map([[passport.payoutId, { passport }]]),
}
