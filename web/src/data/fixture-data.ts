import type { Invoice, Passport, PayoutStep } from './types'

// TASK-14 will supply recorded responses.
export const fixtureData: {
  invoices: readonly Invoice[]
  payoutSteps: ReadonlyMap<string, readonly PayoutStep[]>
  passports: ReadonlyMap<string, { passport: Passport; csvUrl?: string }>
} = {
  invoices: [],
  payoutSteps: new Map(),
  passports: new Map(),
}
