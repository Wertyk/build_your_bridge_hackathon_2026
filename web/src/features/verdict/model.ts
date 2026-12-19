import type { DiffSegment, DuplicateWarning, InjectedText, Invoice, VopOutcome } from '@/data/types'
import { invoiceIdentity, invoiceLifecycle } from '@/lib/invoice'
import { formatMoney } from '@/lib/money'
import { outcomeMeta } from '@/lib/outcomes'
import { formatUtcDateTime } from '@/lib/time'

export interface AccountView {
  bankBin: string
  account: string
}

export interface VerdictView {
  invoiceId: string
  invoiceNumber: string
  accessibleName: string
  supplier: string
  hasInvoiceNumber: boolean
  bankNameFact: string | null
  lifecycle: ReturnType<typeof invoiceLifecycle>
  evidence: string
  accountNotOnFile: boolean
  blockedGuidance: string | null
  outcome: VopOutcome
  blocked: boolean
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

const graphemes = new Intl.Segmenter()
const plain = (text: string): DiffSegment[] => text ? [{ kind: 'equal', text }] : []

function comparisonLetters(text: string) {
  return text.replace(/[Đđ]/g, 'D').normalize('NFKD').toUpperCase().replace(/[^\p{L}\p{N}]/gu, '')
}

/** Project the engine's diff back onto the printed name, retaining accents, case and punctuation. */
function markPrintedName(original: string, diff: DiffSegment[]): DiffSegment[] {
  const compared = diff.map(({ text }) => comparisonLetters(text)).join('')
  if (!compared) return plain(original)

  const letters = Array.from(graphemes.segment(original)).flatMap(({ index, segment }) =>
    Array.from({ length: comparisonLetters(segment).length }, () => ({ from: index, to: index + segment.length })),
  )
  let position = comparisonLetters(original).indexOf(compared)
  if (position === -1) return plain(original)

  const marks: DiffSegment[] = []
  let previous = 0
  for (const { kind, text } of diff) {
    const start = letters[position]?.from
    position += comparisonLetters(text).length
    const end = letters[position - 1]?.to
    if (kind === 'equal' || start === undefined || end === undefined || end <= start || start < previous) continue
    marks.push(...plain(original.slice(previous, start)), { kind, text: original.slice(start, end) })
    previous = end
  }
  return [...marks, ...plain(original.slice(previous))]
}

/** DESIGN.md: character-level marks only when names are close (similarity ≥ 80). */
export function markNames(invoice: Invoice): { invoice: DiffSegment[]; bank: DiffSegment[] } {
  const { nameDiff, similarity, bankName, invoiceName } = invoice.vop
  const identical = [...nameDiff.invoice, ...nameDiff.bank].every(({ kind }) => kind === 'equal')
  if (identical) return { invoice: plain(invoiceName), bank: plain(bankName ?? '') }
  if (similarity !== null && similarity >= CLOSE_SIMILARITY) {
    return { invoice: markPrintedName(invoiceName, nameDiff.invoice), bank: markPrintedName(bankName ?? '', nameDiff.bank) }
  }
  const whole = (text: string): DiffSegment[] => text ? [{ kind: 'replace', text }] : []
  return { invoice: whole(invoiceName), bank: whole(bankName ?? '') }
}

function sentenceFor(invoice: Invoice): string {
  const { outcome, bankName } = invoice.vop
  const holder = bankName
    ? `The bank says this account belongs to ${bankName}.`
    : 'The bank returned no account holder for this QR.'
  switch (outcome) {
    case 'DUPLICATE_INVOICE':
      return 'Countersign has seen this payment before. Paying it again could pay twice.'
    case 'MATCH':
      return bankName ? `The bank confirms this account belongs to ${bankName}.` : holder
    case 'NEW_PAYEE':
      return `Not in your supplier registry. ${holder}`
    default:
      return holder
  }
}

function bankAccountFact(vop: Invoice['vop'], supplier: string): string | null {
  const { bankNameSupplier, bankNameSupplierAccountOnFile: onFile, outcome } = vop
  if (!bankNameSupplier || onFile == null || outcome === 'DUPLICATE_INVOICE' || outcome === 'POSSIBLE_DUPLICATE') return null

  if (vop.blocked && !onFile) {
    return `The bank names ${bankNameSupplier}, a supplier already in your registry, but this account is not on file for them.`
  }
  if (vop.blocked && onFile) {
    // A name mismatch can also occur when both registry entries list the same account.
    const invoiceAccountMissing = outcome === 'DETAILS_CHANGED' || vop.registeredAccounts.length === 0
    return `The bank names ${bankNameSupplier}, and this account is on file for them${invoiceAccountMissing ? `, not for ${supplier}` : ''}.`
  }
  if (outcome === 'NEW_PAYEE' && !onFile) {
    return `The bank names ${bankNameSupplier}, already in your registry under different accounts. Two approvers must confirm this is a new account for them.`
  }
  return null
}

export function toVerdictView(invoice: Invoice, fileName?: string, paidAt?: string | null): VerdictView {
  const marks = markNames(invoice)
  const vop = invoice.vop
  const identity = invoiceIdentity(invoice.invoiceNumber, invoice.supplierName, invoice.id, fileName)
  const accountText = ({ bankBin, account }: AccountView) => `${bankBin} ${account}`
  return {
    invoiceId: invoice.id,
    ...identity,
    bankNameFact: bankAccountFact(vop, identity.supplier),
    lifecycle: invoiceLifecycle(invoice, paidAt),
    accountNotOnFile: vop.outcome === 'DETAILS_CHANGED',
    evidence: [
      `Invoice: ${identity.invoiceNumber}`,
      `Supplier: ${identity.supplier}`,
      `Account in this QR: ${accountText(invoice.qr)}`,
      `At the bank: ${vop.bankName ?? 'No name returned'}`,
      `On file for this supplier: ${vop.registeredAccounts.map(accountText).join(', ') || 'None'}`,
      `Outcome: Blocked (${outcomeMeta[vop.outcome].label})`,
      `Received: ${formatUtcDateTime(invoice.receivedAt)}`,
    ].join(' · '),
    blockedGuidance: !vop.blocked
      ? null
      : vop.outcome === 'DUPLICATE_INVOICE'
        ? 'Find the earlier invoice or payout and check whether it was paid. Countersign will not pay this QR.'
        : `Contact ${invoice.supplierName.trim() || 'the supplier'} through a channel you already trust. Countersign will not pay this QR.`,
    outcome: vop.outcome,
    blocked: vop.blocked,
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
