import { outcomeMeta, type VopOutcome } from '@/lib/outcomes'

export function OutcomeBadge({ outcome }: { outcome: VopOutcome }) {
  const meta = outcomeMeta[outcome]
  const Icon = meta.icon
  return (
    <span
      className="inline-flex h-6 items-center gap-1.5 rounded-[var(--radius)] border px-2 text-xs font-medium whitespace-nowrap"
      style={{
        color: meta.tone,
        borderColor: `color-mix(in oklab, ${meta.tone} 35%, transparent)`,
        background: `color-mix(in oklab, ${meta.tone} 9%, transparent)`,
      }}
    >
      <Icon className="size-3.5" aria-hidden />
      {meta.label}
    </span>
  )
}
