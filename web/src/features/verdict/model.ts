import type { DiffSegment, DuplicateWarning, InjectedText, Invoice, VopOutcome } from '@/data/types'
import { invoiceIdentity } from '@/lib/invoice'
import { formatMoney } from '@/lib/money'

export interface AccountView {
  bankBin: string
  account: string
}

export interface VerdictView {
  invoiceId: string
  invoiceNumber: string
  accessibleName: string
  bankNameSupplier: string | null
  blockedGuidance: string | null
  outcome: VopOutcome
  blocked: boolean
  requiredApprovals: number
  /** One plain sentence: what the bank said, or why the payment cannot go. */
  sentence: string
  invoiceName: string
  bankName: string | null
  invoiceSegments: DiffSegment[]
  bankSegments: DiffSegment[]
  amount: string
  qrAccount: AccountView
  /** Accounts the registry holds for this supplier; empty when the supplier is new. */
  registeredAccounts: AccountView[]
  injectedText: InjectedText[]
  duplicateWarning: DuplicateWarning | null
}

/** DESIGN.md: character-level marks only when names are close (similarity ≥ 80). */
export const CLOSE_SIMILARITY = 80

function joined(segments: DiffSegment[]): string {
  return segments.map((segment) => segment.text).join('')
}

/**
 * Close names keep the engine's character diff (over the normalized names it compared); unrelated names are shown as
 * written on the invoice and as returned by the bank, marked whole, so a fraud never reads like a typo.
 */
export function markNames(invoice: Invoice): { invoice: DiffSegment[]; bank: DiffSegment[] } {
  const { nameDiff, similarity, bankName, invoiceName } = invoice.vop
  const identical = [...nameDiff.invoice, ...nameDiff.bank].every((segment) => segment.kind === 'equal')
  if (identical) {
    // Nothing to mark: show the names as written on the invoice and as returned by the bank.
    const plain = (text: string): DiffSegment[] => (text ? [{ kind: 'equal', text }] : [])
    return { invoice: plain(invoiceName), bank: plain(bankName ?? '') }
  }
  if (similarity !== null && similarity >= CLOSE_SIMILARITY && joined(nameDiff.invoice)) {
    return { invoice: nameDiff.invoice, bank: nameDiff.bank }
  }
  const whole = (text: string): DiffSegment[] => (text ? [{ kind: 'replace', text }] : [])
  return { invoice: whole(invoiceName), bank: whole(bankName ?? '') }
}

function sentenceFor(invoice: Invoice): string {
  const { outcome, bankName } = invoice.vop
  const holder = bankName
    ? `The bank says this account belongs to ${bankName}.`
    : 'The bank returned no account holder for this QR.'
  switch (outcome) {
    case 'DUPLICATE_INVOICE':
      return 'This invoice was already received. Paying it again would pay twice.'
    case 'MATCH':
      return bankName ? `The bank confirms this account belongs to ${bankName}.` : holder
    case 'NEW_PAYEE':
      return `Not in your supplier registry. ${holder}`
    default:
      return holder
  }
}

export function toVerdictView(invoice: Invoice, fileName?: string): VerdictView {
  const marks = markNames(invoice)
  const vop = invoice.vop
  return {
    invoiceId: invoice.id,
    ...invoiceIdentity(invoice.invoiceNumber, invoice.supplierName, invoice.id, fileName),
    bankNameSupplier: vop.bankNameSupplier,
    blockedGuidance: vop.blocked
      ? `Call ${invoice.supplierName.trim() || 'the supplier'} on the number you have on file. Countersign will not pay this QR.`
      : null,
    outcome: vop.outcome,
    blocked: vop.blocked,
    requiredApprovals: vop.requiredApprovals,
    sentence: sentenceFor(invoice),
    invoiceName: vop.invoiceName,
    bankName: vop.bankName,
    invoiceSegments: vop.invoiceName.trim() ? marks.invoice : [],
    bankSegments: vop.bankName?.trim() ? marks.bank : [],
    amount: formatMoney(invoice.amount, invoice.currency),
    qrAccount: { bankBin: invoice.qr.bankBin, account: invoice.qr.account },
    registeredAccounts: vop.registeredAccounts.map(({ bankBin, account }) => ({ bankBin, account })),
    injectedText: invoice.injectedText,
    duplicateWarning: invoice.duplicateWarning,
  }
}
