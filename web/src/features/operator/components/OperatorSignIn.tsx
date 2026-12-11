import { CircleAlert, Clock } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'

import type { useOperatorSession } from '../hooks/useOperator'

export function OperatorSignIn({ operator }: { operator: ReturnType<typeof useOperatorSession> }) {
  const { request, error, tokenInput } = operator
  const switching = operator.name && !request?.rejected

  return (
    <Dialog open={request !== null} onOpenChange={(open) => { if (!open) operator.closeSignIn() }}>
      <DialogContent
        showCloseButton={false}
        initialFocus={tokenInput}
        className="max-h-[calc(100dvh-2rem)] overflow-y-auto rounded-md border p-4 shadow-[0_8px_24px_-8px_color-mix(in_srgb,var(--foreground)_25%,transparent)] ring-0 sm:p-6"
      >
        <DialogHeader className="gap-1.5">
          <DialogTitle className="text-lg/6 font-semibold">{switching ? `Switch from ${operator.name}` : 'Operator sign-in'}</DialogTitle>
          <DialogDescription>Tokens are issued by the Countersign operator; one token per approver.</DialogDescription>
        </DialogHeader>
        {request?.rejected && !error && (
          <p role="alert" className="flex items-start gap-2 text-danger">
            <CircleAlert aria-hidden className="mt-0.5 size-4 shrink-0" />
            {operator.rejectionMessage}
          </p>
        )}
        <form className="space-y-4" onSubmit={operator.signIn}>
          <div className="space-y-1.5">
            <Label htmlFor="operator-token" className="text-xs">Operator token</Label>
            <Input
              ref={tokenInput}
              id="operator-token"
              type="password"
              autoComplete="off"
              disabled={operator.pending}
              aria-invalid={Boolean(error)}
              aria-describedby={error ? 'operator-token-error' : undefined}
              className="rounded-md bg-background focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2"
            />
            {error && (
              <p id="operator-token-error" role="alert" className="flex items-start gap-2 text-xs text-danger">
                <CircleAlert aria-hidden className="size-4 shrink-0" />
                {error}
              </p>
            )}
          </div>
          <div className="flex justify-end gap-2 border-t pt-3">
            <DialogClose render={<Button type="button" variant="ghost" className="rounded-md" />}>Cancel</DialogClose>
            <Button type="submit" disabled={operator.pending} className="rounded-md focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2">
              {operator.pending && <Clock aria-hidden />}
              {operator.pending ? 'Checking token…' : switching ? 'Switch operator' : 'Sign in'}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  )
}
