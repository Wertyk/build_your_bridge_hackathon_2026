import { CircleCheck, CircleX } from 'lucide-react'

import { Details } from '@/components/ui/details'
import type { TimelineStage } from '../model'

type Check = NonNullable<TimelineStage['checks']>[number]

function formatValue(value: Check['actual']) {
  return typeof value === 'string' ? value : JSON.stringify(value)
}

export function XdrChecklist({ checks }: { checks: readonly Check[] }) {
  const passed = checks.filter(({ ok }) => ok).length
  const failed = passed < checks.length
  const Icon = failed ? CircleX : CircleCheck

  return (
    <section aria-label="XDR guard checklist" className="mt-2 max-w-lg">
      <Details key={String(failed)} open={failed} label={<><Icon aria-hidden className={failed ? 'size-4 text-danger' : 'size-4 text-foreground'} />{passed} of {checks.length} checks passed{failed && ' · failed checks'}</>}>
        <dl className="divide-y border-y text-xs">
          {checks.map(({ name, label, ok }) => {
            const CheckIcon = ok ? CircleCheck : CircleX
            return (
              <div key={name} className="flex items-center justify-between gap-2 py-1.5">
                <dt className="wrap-anywhere">{label}</dt>
                <dd className={`inline-flex shrink-0 items-center gap-1.5 ${ok ? 'text-foreground' : 'text-danger'}`}>
                  <CheckIcon aria-hidden className="size-4 shrink-0" />
                  {ok ? 'passed' : 'failed'}
                </dd>
              </div>
            )
          })}
        </dl>
        <Details className="mt-2">
          <div className="divide-y rounded-md border bg-background px-3">
            {checks.map(({ name, expected, actual }) => (
              <div key={name} className="space-y-2 py-3 text-xs">
                <p className="font-mono font-medium wrap-anywhere">{name}</p>
                <dl className="grid gap-2 sm:grid-cols-2 sm:gap-4">
                  <div className="min-w-0">
                    <dt className="text-muted-foreground">Expected</dt>
                    <dd className="mt-1 font-mono wrap-anywhere whitespace-pre-wrap">{formatValue(expected)}</dd>
                  </div>
                  <div className="min-w-0">
                    <dt className="text-muted-foreground">Actual</dt>
                    <dd className="mt-1 font-mono wrap-anywhere whitespace-pre-wrap">{formatValue(actual)}</dd>
                  </div>
                </dl>
              </div>
            ))}
          </div>
        </Details>
      </Details>
    </section>
  )
}
