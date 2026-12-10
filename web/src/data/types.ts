// Temporary UI contracts. TASK-14 will replace these with types generated from openapi.json.
export interface Invoice {
  id: string
  invoiceHash: string
  amount: string
  currency: string
  vop: VopResult
}

export interface VopResult {
  outcome: 'match' | 'close' | 'no_match' | 'new_payee' | 'details_changed' | 'duplicate'
  requiredApprovals: number
  blocked: boolean
  similarity: number | null
  nameDiff: { kind: 'equal' | 'insert' | 'delete'; text: string }[]
  invoiceName: string
  bankName: string | null
}

export interface Batch {
  id: string
  invoiceIds: string[]
  approvedBy: string[]
  requiredApprovals: number
  quoteExpiresAt: string
  usdcCeiling: string
}

export interface PayoutStep {
  step: string
  status: string
  stellarStatus: string
  gaianStatus: string
  txHash?: string
  at: string
  xdrChecks?: XdrCheck[]
}

export interface XdrCheck {
  name: string
  ok: boolean
  expected: string
  actual: string
}

export interface Passport {
  id: string
  invoiceHash: string
  vop: VopResult
  approvedBy: string[]
  treasuryToVaultTxHash: string
  vaultToGaianTxHash: string
  gaianOrderId: string
  fiatAmount: string
  fiatCurrency: string
  gaianRate: string
  reflectorRate: string | null
}
