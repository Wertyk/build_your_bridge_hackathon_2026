import { expect, it } from 'vitest'
import { formatMoney } from '@/lib/money'

it.each([
  ['3920000.0000000', 'VND', {}, '3,920,000 VND'],
  ['42800.5000000', 'PHP', {}, '42,800.50 PHP'],
  ['2.1313699', 'USDC', {}, '2.13 USDC'],
  ['2.1313699', 'USDC', { exact: true }, '2.1313699 USDC'],
  ['1234', 'USDC', { exact: true }, '1,234.0000000 USDC'],
] as const)('formats %s %s', (amount, currency, options, expected) => {
  expect(formatMoney(amount, currency, options)).toBe(expected)
})
