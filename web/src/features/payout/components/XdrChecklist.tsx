import { ChevronRight, CircleCheck, CircleX } from 'lucide-react'

import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible'
import type { TimelineStage } from '../model'

type Check = NonNullable<TimelineStage['checks']>[number]

function formatValue(value: Check['actual']) {
  return typeof value === 'string' ? value : JSON.stringify(value)
}

export function XdrChecklist({ checks }: { checks: readonly Check[] }) {
  return (
    <section aria-label="XDR guard checklist" className="mt-3 max-w-lg">
      <dl className="divide-y border-y text-xs">
        {checks.map(({ name, label, ok }) => {
          const Icon = ok ? CircleCheck : CircleX
          return (
            <div key={name} className="flex items-center justify-between gap-2 py-1.5">
              <dt className="wrap-anywhere">{label}</dt>
              <dd className={`inline-flex shrink-0 items-center gap-1.5 ${ok ? 'text-success' : 'text-danger'}`}>
                <Icon aria-hidden className="size-4 shrink-0" />
                {ok ? 'passed' : 'failed'}
              </dd>
            </div>
          )
        })}
      </dl>
      <Collapsible>
        <CollapsibleTrigger className="group/details mt-2 inline-flex min-h-8 items-center gap-1.5 rounded-md px-2 text-sm font-medium hover:bg-muted focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring">
          <ChevronRight aria-hidden className="size-4 group-aria-expanded/details:rotate-90" />
          Details
        </CollapsibleTrigger>
        <CollapsibleContent className="mt-2 divide-y rounded-md border bg-background px-3">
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
        </CollapsibleContent>
      </Collapsible>
    </section>
  )
}
