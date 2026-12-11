export function invoiceIdentity(invoiceNumber: string, supplierName: string, id: string, fileName?: string) {
  return {
    invoiceNumber: invoiceNumber.trim() || 'No invoice number',
    supplier: supplierName.trim() || 'No supplier name given',
    accessibleName: invoiceNumber.trim() || fileName || id,
  }
}
