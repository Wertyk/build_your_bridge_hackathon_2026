import type { Approval } from '@/data/types'
import { formatUsdcCeiling } from '@/lib/money'
import { formatUtcTime } from '@/lib/time'

export const secondApprovalQuote = 'The ceiling holds; a fresh quote is taken when the second approver signs.'

export const batchSecondApprovalQuote = 'Waiting for another operator. After the second approval and vault funding, Countersign takes a fresh quote and checks it against this ceiling.'

export const ceilingHelp = 'The ceiling is the maximum USDC this approval allows.'

export function approvalLabel({ kind, ceilingUsdc }: Approval) {
  if (kind === 'custody') return 'Fystack withdrawal'
  const label = kind === 'reapproval' ? 'Re-approved' : 'Batch'
  if (!ceilingUsdc) return label
  return `${label} · Approved ceiling ${formatUsdcCeiling(ceilingUsdc)}`
}

export function alreadyApproved(at: string) {
  return `You approved at ${formatUtcTime(at)}. The next approval must come from another operator.`
}
