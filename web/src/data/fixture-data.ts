import type { Invoice, Passport, PayoutEvent } from './types'
// Built by countersign/scripts/build_api_fixtures.py from recorded Gaian sandbox parseQr responses;
// provenance of every field: countersign/tests/fixtures/api/README.md.
import recordedInvoices from '../../../tests/fixtures/api/invoices.json'

export const fixtureData: {
  invoices: readonly Invoice[]
  payoutEvents: ReadonlyMap<string, readonly PayoutEvent[]>
  passports: ReadonlyMap<string, { passport: Passport; csvUrl?: string }>
} = {
  // The backend validates these against the Invoice DTO (tests/adapters/test_api_fixtures.py).
  invoices: recordedInvoices as Invoice[],
  // Payout events and passports arrive with the live testnet run (TASK-14 queue 2b).
  payoutEvents: new Map(),
  passports: new Map(),
}
