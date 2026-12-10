import { UserRound } from 'lucide-react'

import { Button } from '@/components/ui/button'

import { useOperator } from './hooks/useOperator'

const secondary = 'rounded-md border-input focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2'

export function OperatorControls() {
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
    <div className="flex flex-wrap items-center gap-x-3 gap-y-2 print:hidden">
      <span className="flex items-center gap-1.5 text-xs text-muted-foreground" role="status">
        <UserRound aria-hidden className="size-4 shrink-0" />
        Signed in as operator
      </span>
      <Button type="button" variant="outline" aria-haspopup="dialog" className={secondary} onClick={operator.openSignIn}>
        Switch operator
      </Button>
      <Button type="button" variant="ghost" className="rounded-md focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2" onClick={operator.signOut}>
        Sign out
      </Button>
    </div>
  )
}
