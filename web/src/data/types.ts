// Wire types of the Countersign HTTP API, generated from countersign/openapi.json.
// After a backend contract change run `npm run gen:types`; never edit schema.d.ts by hand.
import type { components } from './schema'

type Schemas = components['schemas']

export type ApiMeta = Schemas['ApiMeta']
export type SupplierName = Schemas['SupplierName']
export type Invoice = Schemas['Invoice']
export type DuplicateWarning = Schemas['DuplicateWarning']
export type InvoiceUpload = { file: File; supplierName?: string; invoiceNumber?: string }
export type VopResult = Schemas['VopResult']
export type VopOutcome = Schemas['VopOutcome']
export type DiffSegment = Schemas['DiffSegment']
export type NameDiff = Schemas['NameDiff']
export type InjectedText = Schemas['InjectedText']
export type QrDetails = Schemas['QrDetails']
export type Approval = Schemas['Approval']
export type Quote = Schemas['Quote']
export type Batch = Schemas['Batch']
export type PayoutStarted = Schemas['PayoutStarted']
export type DecisionQuote = Schemas['DecisionQuote']
export type PayoutDecisionRequest = Schemas['PayoutDecisionRequest']
export type PayoutDecision = Schemas['PayoutDecision']
export type PayoutEvent = Schemas['PayoutEvent']
export type PayoutState = Schemas['PayoutState']
export type StellarStatus = Schemas['StellarStatus']
export type GaianStatus = Schemas['GaianStatus']
export type XdrCheck = Schemas['XdrCheck']
export type XdrTimeBounds = Schemas['XdrTimeBounds']
export type Fx = Schemas['Fx']
export type StatusSources = Schemas['StatusSources']
export type Passport = Schemas['Passport']

export type OperatorIdentity = Schemas['OperatorIdentity']
export type PayoutSummary = Schemas['PayoutSummary']
export type PassportSummary = Schemas['PassportSummary']
