import { UserRound } from 'lucide-react'

import { Button } from '@/components/ui/button'

import { useOperator } from './hooks/useOperator'

const secondary = 'rounded-md border-input focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2'

export function OperatorControls({ primarySwitch = false, hideSwitch = false }: { primarySwitch?: boolean; hideSwitch?: boolean }) {
  const operator = useOperator()
  if (!operator.live) return null

  if (!operator.signedIn) {
    return (
      <Button type="button" variant="outline" aria-haspopup="dialog" className={secondary} onClick={operator.openSignIn}>
        Operator sign-in
      </Button>
    )
  }

  return (
    <div className="min-w-0 max-sm:w-full print:hidden">
      <div className="flex items-center gap-x-1 sm:gap-x-2">
        <span className="flex min-w-0 items-center gap-1.5 text-xs text-muted-foreground" title={`Signed in as ${operator.name}`}>
          <UserRound aria-hidden className="size-4 shrink-0" />
          <span className="truncate">Signed in as {operator.name}</span>
        </span>
        {!hideSwitch && <Button type="button" variant={primarySwitch && !operator.request ? 'default' : 'outline'} aria-haspopup="dialog" className={`${secondary} shrink-0 max-sm:px-2 max-sm:text-xs`} onClick={operator.openSignIn}>
          Switch operator
        </Button>}
        <Button type="button" variant="ghost" className="shrink-0 rounded-md focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 max-sm:px-2 max-sm:text-xs" onClick={operator.signOut}>
          Sign out
        </Button>
      </div>
      <p role="status" className="text-xs text-muted-foreground">{operator.switchNotice}</p>
    </div>
  )
}
