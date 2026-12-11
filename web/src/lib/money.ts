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

/** Format a decimal string from the API, e.g. "3920000.0000000" VND → "3,920,000 VND".
 * Digits past the currency's minor units are rounded half up (away from zero), never cut. */
export function formatMoney(amount: string, currency: string, options: { exact?: boolean } = {}): string {
  const digits = options.exact && currency === 'USDC' ? USDC_DECIMALS : fractionDigits(currency)
  const [signedWhole, fraction = ''] = amount.split('.')
  const negative = signedWhole.startsWith('-')
  const padded = fraction.padEnd(digits + 1, '0')
  const roundUp = Number(padded[digits]) >= 5 ? 1n : 0n
  const units = BigInt((negative ? signedWhole.slice(1) : signedWhole) + padded.slice(0, digits)) + roundUp
  const scale = 10n ** BigInt(digits)
  const shown = digits > 0 ? `.${String(units % scale).padStart(digits, '0')}` : ''
  return `${negative && units > 0n ? '-' : ''}${groupWhole(String(units / scale))}${shown} ${currency}`
}

/** Preserve every fractional digit from the API when formatting a fiat rate per USDC. */
export function formatRate(rate: string, currency: string): string {
  const [whole, fraction] = rate.split('.')
  return `${groupWhole(whole)}${fraction ? `.${fraction}` : ''} ${currency} per USDC`
}

/** Compare API decimal amounts without losing precision near the approved ceiling. */
export function usdcUnits(amount: string): bigint {
  const [whole, fraction = ''] = amount.split('.')
  return BigInt(whole + fraction.padEnd(USDC_DECIMALS, '0'))
}

/** Show a non-negative API ceiling rounded up to the next cent when needed, preserving exact comparisons elsewhere. */
export function formatUsdcCeiling(amount: string) {
  const unitsPerCent = 10n ** BigInt(USDC_DECIMALS - 2)
  const cents = (usdcUnits(amount) + unitsPerCent - 1n) / unitsPerCent
  return formatMoney(`${cents / 100n}.${String(cents % 100n).padStart(2, '0')}`, 'USDC')
}

/** Sum API money strings in their shared seven-decimal wire precision. */
export function sumMoney(amounts: readonly string[]): string {
  const scale = 10n ** BigInt(USDC_DECIMALS)
  const total = amounts.reduce((sum, amount) => sum + usdcUnits(amount), 0n)
  return `${total / scale}.${String(total % scale).padStart(USDC_DECIMALS, '0')}`
}

export function formatUsdcDifference(quote: string, ceiling: string) {
  const cap = usdcUnits(ceiling)
  const difference = usdcUnits(quote) - cap
  const sign = difference > 0n ? '+' : difference < 0n ? '-' : ''
  const absolute = difference < 0n ? -difference : difference
  const whole = absolute / 10_000_000n
  const fraction = String(absolute % 10_000_000n).padStart(USDC_DECIMALS, '0')
  const amount = sign + formatMoney(`${whole}.${fraction}`, 'USDC')
  if (cap === 0n) return amount
  const percent = new Intl.NumberFormat('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
    .format(Number((absolute * 10_000n + cap / 2n) / cap) / 100)
  return `${amount} (${sign}${percent}%)`
}
