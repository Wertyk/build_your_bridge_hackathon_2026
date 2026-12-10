import {
  CircleCheck,
  CircleDot,
  CircleX,
  Copy,
  Files,
  ShieldAlert,
  UserPlus,
  type LucideIcon,
} from 'lucide-react'
import type { VopOutcome } from '@/data/types'

export type { VopOutcome }

// DESIGN.md, Check badges: text + icon, always both; the state colour only reinforces.
export const outcomeMeta: Record<VopOutcome, { label: string; icon: LucideIcon; tone: string }> = {
  MATCH: { label: 'Match', icon: CircleCheck, tone: 'var(--success)' },
  CLOSE: { label: 'Close match', icon: CircleDot, tone: 'var(--warning)' },
  NO_MATCH: { label: 'No match', icon: CircleX, tone: 'var(--danger)' },
  NEW_PAYEE: { label: 'New payee', icon: UserPlus, tone: 'var(--info)' },
  DETAILS_CHANGED: { label: 'Details changed', icon: ShieldAlert, tone: 'var(--danger)' },
  DUPLICATE_INVOICE: { label: 'Duplicate', icon: Copy, tone: 'var(--danger)' },
  // Not blocked: same account and amount as an earlier invoice, so two approvers must agree.
  POSSIBLE_DUPLICATE: { label: 'Possible duplicate', icon: Files, tone: 'var(--warning)' },
}
