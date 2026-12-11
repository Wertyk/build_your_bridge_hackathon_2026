import type { ApiMeta, Batch, Invoice, Passport, PassportSummary, PayoutEvent, PayoutSummary, SupplierName } from './types'
// Built by countersign/scripts/build_api_fixtures.py from recorded Gaian sandbox responses and the live testnet run
// (TASK-15); provenance of every field: countersign/tests/fixtures/api/README.md. The backend validates each file
// against its DTO (tests/adapters/test_api_fixtures.py).
import recordedBatchAwaiting from '../../../tests/fixtures/api/batch-awaiting-approval.json'
import recordedBatchPaid from '../../../tests/fixtures/api/batch.json'
import recordedBatches from '../../../tests/fixtures/api/batches.json'
import recordedSuppliers from '../../../tests/fixtures/api/suppliers.json'
import recordedInvoices from '../../../tests/fixtures/api/invoices.json'
import recordedPassport from '../../../tests/fixtures/api/passport.json'
import recordedPayoutEvents from '../../../tests/fixtures/api/payout-events.json'

import recordedPassportList from '../../../tests/fixtures/api/passports.json'
import recordedPayoutSummary from '../../../tests/fixtures/api/payout-summary.json'

const passport = recordedPassport as Passport
const payoutEvents = recordedPayoutEvents as PayoutEvent[]

// Match the API export conventions: dotted object keys, JSON arrays, empty nulls and RFC 4180 quoting.
function csvFields(record: object, prefix = ''): [string, string][] {
  return (Object.entries(record) as [string, unknown][]).flatMap(([key, value]) => {
    const column = prefix + key
    if (value && typeof value === 'object' && !Array.isArray(value)) return csvFields(value, `${column}.`)
    return [[column, Array.isArray(value) ? JSON.stringify(value) : String(value ?? '')]]
  })
}

const fields = csvFields(passport)
const csvRow = (values: string[]) => values.map((value) => `"${value.replaceAll('"', '""')}"`).join(',')
const csv = `${csvRow(fields.map(([key]) => key))}\r\n${csvRow(fields.map(([, value]) => value))}\r\n`

export const fixtureData: {
  meta: ApiMeta
  suppliers: readonly SupplierName[]
  invoices: readonly Invoice[]
  batchList: readonly Batch[]
  /** The recorded batch before approval, keyed by id: what the approval screen opens. */
  batches: ReadonlyMap<string, Batch>
  /** The same recorded batch after its payout completed. */
  paidBatches: ReadonlyMap<string, Batch>
  payoutEvents: ReadonlyMap<string, readonly PayoutEvent[]>
  passportList: readonly PassportSummary[]
  payoutSummary: PayoutSummary
  passports: ReadonlyMap<string, { passport: Passport; csvUrl?: string }>
} = {
  meta: {
    mode: 'replay',
    network: 'testnet',
    // The recording starts with the first payout event (withdrawal requested).
    recordedAt: payoutEvents[0].at,
    recording: 'testnet-run-2026-12-10',
  },
  suppliers: recordedSuppliers,
  invoices: recordedInvoices as Invoice[],
  batchList: recordedBatches as Batch[],
  batches: new Map([[recordedBatchAwaiting.id, recordedBatchAwaiting as Batch]]),
  paidBatches: new Map([[recordedBatchPaid.id, recordedBatchPaid as Batch]]),
  payoutEvents: new Map([[payoutEvents[0].payoutId, payoutEvents]]),
  passportList: recordedPassportList,
  payoutSummary: recordedPayoutSummary as PayoutSummary,
  passports: new Map([[passport.payoutId, { passport, csvUrl: `data:text/csv;charset=utf-8,${encodeURIComponent(csv)}` }]]),
}
