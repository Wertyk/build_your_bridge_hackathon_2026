import { ArrowRight, CircleAlert, History } from 'lucide-react'

import { Alert, AlertTitle } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'

import type { DemoLink } from '../hooks/useReplayPath'

export function ReplayBanner(props: { recordedDate: string | null; links: DemoLink[]; current: number; next?: DemoLink } | { retry: () => void }) {
  if ('retry' in props) {
    return (
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b bg-muted px-4 py-2 md:px-6 print:hidden">
        <p role="alert" className="flex items-center gap-2 text-sm text-danger">
          <CircleAlert aria-hidden className="size-4 shrink-0" />
          Could not verify the app mode.
        </p>
        <Button type="button" variant="outline" className="rounded-md border-input" onClick={props.retry}>
          Retry app mode
        </Button>
      </div>
    )
  }

  return (
    <Alert role="note" aria-label="Replay mode" className="rounded-none border-x-0 border-t-0 bg-muted px-4 py-3 md:px-6 print:hidden">
      <History aria-hidden />
      <AlertTitle className="text-xs leading-relaxed tabular-nums">
        {`Replay of a recorded Stellar testnet run · ${props.recordedDate ? `${props.recordedDate} · ` : ''}read-only. Live payouts need an operator.`}
      </AlertTitle>
      <div className="col-start-2 space-y-1.5 text-xs text-muted-foreground">
        {props.links.length > 0 && (
          <nav aria-label="Recorded demo">
            <ol className="flex flex-wrap items-baseline gap-x-3 gap-y-0.5">
              {props.links.map(({ label, href }, index) => (
                <li key={label} className="inline-flex items-center gap-2">
                  <a
                    href={href}
                    aria-current={index === props.current ? 'step' : undefined}
                    className="inline-flex min-h-11 items-center gap-1 font-medium text-info underline underline-offset-4 aria-[current=step]:font-bold aria-[current=step]:text-foreground md:min-h-7"
                  >
                    <span className="tabular-nums">{index + 1}.</span> {label}
                  </a>
                </li>
              ))}
              {props.next && (
                <li>
                  <a href={props.next.href} aria-description={props.next.label} className="inline-flex min-h-11 items-center gap-1 font-medium text-info underline underline-offset-4 md:min-h-7">
                    Next <ArrowRight aria-hidden className="size-3" />
                  </a>
                </li>
              )}
            </ol>
          </nav>
        )}
        <p>Quorum, the quote countdown and re-pricing are shown in live mode only.</p>
      </div>
    </Alert>
  )
}
