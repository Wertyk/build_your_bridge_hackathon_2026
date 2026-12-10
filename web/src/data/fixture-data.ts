import type { Invoice, Passport, PayoutEvent } from './types'

// TASK-14 will supply responses built from recorded sandbox and testnet runs.
export const fixtureData: {
  invoices: readonly Invoice[]
  payoutEvents: ReadonlyMap<string, readonly PayoutEvent[]>
  passports: ReadonlyMap<string, { passport: Passport; csvUrl?: string }>
} = {
  invoices: [],
  payoutEvents: new Map(),
  passports: new Map(),
}
