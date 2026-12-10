import { CircleAlert, History } from 'lucide-react'

import { Alert, AlertTitle } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'

export function ReplayBanner(props: { recordedDate: string | null } | { retry: () => void }) {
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
    </Alert>
  )
}
