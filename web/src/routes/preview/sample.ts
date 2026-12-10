/**
 * Specimen content for the /preview design page only.
 *
 * Synthetic demo registry and invoices: every name, account and amount here is fictional.
 * The outcome, approvals and name diff of each row were computed by Countersign's own
 * verification engine (countersign.domain.vop.verify_payee) on 2026-12-10, not written by hand.
 * Product screens never read this file; they get data through src/data.
 */

export type Outcome =
  | "MATCH"
  | "CLOSE"
  | "NO_MATCH"
  | "NEW_PAYEE"
  | "DETAILS_CHANGED"
  | "DUPLICATE_INVOICE"

export type DiffSegment = { kind: "equal" | "insert" | "delete" | "replace"; text: string }

export type SampleRow = {
  invoice: string
  invoiceName: string
  bankName: string
  bankBin: string
  account: string
  currency: "VND" | "PHP"
  amount: number
  outcome: Outcome
  requiredApprovals: number
  blocked: boolean
  similarity: number | null
  nameDiff: { invoice: DiffSegment[]; bank: DiffSegment[] }
}

export const registeredAccount = { bankBin: "970436", account: "0071000123456" }

export const sampleRows: SampleRow[] = [
  {
    invoice: "INV-2026-0131",
    invoiceName: "Saigon Roasters Co., Ltd",
    bankName: "CONG TY TNHH SAIGON ROASTERS",
    bankBin: "970436",
    account: "0071000123456",
    currency: "VND",
    amount: 18450000,
    outcome: "MATCH",
    requiredApprovals: 1,
    blocked: false,
    similarity: 100,
    nameDiff: {
      invoice: [{ kind: "equal", text: "SAIGON ROASTERS" }],
      bank: [{ kind: "equal", text: "SAIGON ROASTERS" }],
    },
  },
  {
    invoice: "INV-2026-0132",
    invoiceName: "Mabuhay Print Corporation",
    bankName: "MABUHAY PRINT CORP",
    bankBin: "010330",
    account: "1234567890",
    currency: "PHP",
    amount: 42800,
    outcome: "MATCH",
    requiredApprovals: 1,
    blocked: false,
    similarity: 100,
    nameDiff: {
      invoice: [{ kind: "equal", text: "MABUHAY PRINT" }],
      bank: [{ kind: "equal", text: "MABUHAY PRINT" }],
    },
  },
  {
    invoice: "INV-2026-0133",
    invoiceName: "Hoi An Lantern Workshop",
    bankName: "HOI AN LANTERN WORKSHOP",
    bankBin: "970422",
    account: "0400118899",
    currency: "VND",
    amount: 6200000,
    outcome: "NEW_PAYEE",
    requiredApprovals: 2,
    blocked: false,
    similarity: null,
    nameDiff: {
      invoice: [{ kind: "equal", text: "HOI AN LANTERN WORKSHOP" }],
      bank: [{ kind: "equal", text: "HOI AN LANTERN WORKSHOP" }],
    },
  },
  {
    invoice: "INV-2026-0134",
    invoiceName: "Saigon Roasters Co., Ltd",
    bankName: "TRAN THI BICH",
    bankBin: "970418",
    account: "9912004455",
    currency: "VND",
    amount: 18450000,
    outcome: "DETAILS_CHANGED",
    requiredApprovals: 0,
    blocked: true,
    similarity: null,
    nameDiff: {
      invoice: [
        { kind: "replace", text: "S" },
        { kind: "equal", text: "A" },
        { kind: "delete", text: "IGO" },
        { kind: "equal", text: "N " },
        { kind: "delete", text: "ROAS" },
        { kind: "equal", text: "T" },
        { kind: "replace", text: "ERS" },
      ],
      bank: [
        { kind: "replace", text: "TR" },
        { kind: "equal", text: "A" },
        { kind: "equal", text: "N " },
        { kind: "equal", text: "T" },
        { kind: "replace", text: "HI BICH" },
      ],
    },
  },
  {
    invoice: "INV-2026-0118",
    invoiceName: "Bao Bi Dong A",
    bankName: "CONG TY CP BAO BI DONG A",
    bankBin: "970415",
    account: "113000222333",
    currency: "VND",
    amount: 9730000,
    outcome: "DUPLICATE_INVOICE",
    requiredApprovals: 0,
    blocked: true,
    similarity: null,
    nameDiff: {
      invoice: [{ kind: "equal", text: "BAO BI DONG A" }],
      bank: [{ kind: "equal", text: "BAO BI DONG A" }],
    },
  },
]

export const blockedRow = sampleRows[3]
