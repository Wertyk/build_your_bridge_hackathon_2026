// DESIGN.md, the Money Rule: tabular figures, thousands separators, ISO code after the number.
// Fiat uses the currency's own minor units (VND 0, PHP 2); USDC shows all 7 decimals only when asked.

const USDC_DECIMALS = 7

function groupWhole(whole: string): string {
  const negative = whole.startsWith('-')
  const grouped = BigInt(negative ? whole.slice(1) : whole).toLocaleString('en-US')
  return negative ? `-${grouped}` : grouped
}

function fractionDigits(currency: string): number {
  if (currency === 'USDC') return 2
  try {
    return new Intl.NumberFormat('en-US', { style: 'currency', currency }).resolvedOptions()
      .maximumFractionDigits ?? 2
  } catch {
    return 2
  }
}

/** Format a decimal string from the API, e.g. "3920000.0000000" VND → "3,920,000 VND". */
export function formatMoney(amount: string, currency: string, options: { exact?: boolean } = {}): string {
  const digits = options.exact && currency === 'USDC' ? USDC_DECIMALS : fractionDigits(currency)
  const [whole, fraction = ''] = amount.split('.')
  const shown = digits > 0 ? `.${(fraction + '0'.repeat(digits)).slice(0, digits)}` : ''
  return `${groupWhole(whole)}${shown} ${currency}`
}

/** Preserve every fractional digit from the API when formatting a fiat rate per USDC. */
export function formatRate(rate: string, currency: string): string {
  const [whole, fraction] = rate.split('.')
  return `${groupWhole(whole)}${fraction ? `.${fraction}` : ''} ${currency} per USDC`
}
