import type { Invoice } from '@/data/types'
import { batchUrl, passportUrl, payoutUrl } from './records'
import { formatUtcDayAndMonth } from './time'

export function invoiceLifecycle(invoice: Invoice, paidAt?: string | null) {
  const { status, vop, payoutId, batchId } = invoice
  const approvals = `Needs ${vop.requiredApprovals} approval${vop.requiredApprovals === 1 ? '' : 's'}`
  const paid = paidAt ? `Paid ${formatUtcDayAndMonth(paidAt)}` : 'Paid'
  const inPayout = status === 'paying' || status === 'needs_decision'
  const caption = {
    open: approvals, in_batch: 'In batch', paying: 'In payout', needs_decision: 'Needs a decision',
    paid, blocked: 'Blocked', cancelled: 'Cancelled', failed: 'Failed',
  }[status]
  const record = status === 'paid' && payoutId ? { href: passportUrl(payoutId), label: 'Open passport' }
    : inPayout && payoutId ? { href: payoutUrl(payoutId), label: 'Open payout' }
    : batchId ? { href: batchUrl(batchId), label: 'Open batch' }
    : undefined
  return { caption, record, verdictCaption: inPayout ? 'In payout' : caption }
}

export function invoiceIdentity(invoiceNumber: string, supplierName: string, id: string, fileName?: string) {
  return {
    hasInvoiceNumber: Boolean(invoiceNumber.trim()),
    invoiceNumber: invoiceNumber.trim() || 'No invoice number',
    supplier: supplierName.trim() || 'No supplier name given',
    accessibleName: invoiceNumber.trim() || fileName || id,
  }
}
