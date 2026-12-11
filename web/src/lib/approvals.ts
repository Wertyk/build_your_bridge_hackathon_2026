import type { Approval } from '@/data/types'
import { formatMoney, formatUsdcCeiling } from '@/lib/money'
import { formatUtcTime } from '@/lib/time'

export const ceilingHelp = 'The ceiling is the maximum USDC this approval allows.'

export function approvalLabel({ kind, ceilingUsdc }: Approval) {
  if (kind === 'custody') return 'Fystack withdrawal'
  const label = kind === 'reapproval' ? 'New price' : 'Batch'
  if (!ceilingUsdc) return label
  const ceiling = kind === 'reapproval' ? formatUsdcCeiling(ceilingUsdc) : formatMoney(ceilingUsdc, 'USDC')
  return `${label} · ceiling ${ceiling}`
}

export function alreadyApproved(at: string) {
  return `You approved at ${formatUtcTime(at)}. The next approval must come from another operator.`
}
