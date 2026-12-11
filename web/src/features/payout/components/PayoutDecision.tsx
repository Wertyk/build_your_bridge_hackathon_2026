import { CircleAlert, CircleCheck, CircleX, Clock, Lock } from 'lucide-react'

import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from '@/components/ui/alert-dialog'
import { Button } from '@/components/ui/button'

import type { usePayoutDecision } from '../hooks/usePayoutDecision'

type Decision = ReturnType<typeof usePayoutDecision>

const focus = 'rounded-md focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2'

export function PayoutDecisionNotice({ feedback, ceiling }: Pick<Decision, 'feedback' | 'ceiling'>) {
  if (!feedback && !ceiling) return null

  return (
    <div className="space-y-1">
      {feedback?.status === 'error' && (
        <p role="alert" className="flex items-start gap-2 text-sm text-danger">
          <CircleAlert aria-hidden className="mt-0.5 size-4 shrink-0" />
          {feedback.message}
        </p>
      )}
      {feedback?.status === 'done' && (
        <p role="status" className="flex items-start gap-2 text-sm">
          <CircleCheck aria-hidden className="mt-0.5 size-4 shrink-0 text-success" />
          {feedback.message}
        </p>
      )}
      {ceiling && (
        <dl className="flex flex-wrap items-baseline gap-x-2 gap-y-1 text-sm">
          <dt className="text-muted-foreground">{ceiling.label}</dt>
          <dd className="font-medium tabular-nums">{ceiling.value}</dd>
        </dl>
      )}
    </div>
  )
}

export function PayoutDecision({ decision }: { decision: Decision }) {
  const { view, blocked, pendingAction, confirmationOpen, onConfirmationChange } = decision
  if (!view.visible) return null

  return (
    <section aria-labelledby="payout-decision-title" className="mt-4 space-y-3 border-y py-3">
      <h2 id="payout-decision-title" className="flex items-center gap-2 text-lg font-semibold">
        <CircleAlert aria-hidden className="size-4 shrink-0 text-warning" />
        Operator decision
      </h2>
      {view.reason && <p className="text-sm break-words whitespace-pre-wrap text-warning">{view.reason}</p>}
      {view.disabledReason && (
        <p className="flex items-start gap-2 text-sm text-muted-foreground">
          <Lock aria-hidden className="mt-0.5 size-4 shrink-0" />
          {view.disabledReason}
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        <Button type="button" className={focus} disabled={blocked} onClick={decision.approve}>
          {pendingAction === 'reapprove' && <Clock aria-hidden />}
          {pendingAction === 'reapprove' ? 'Recording approval…' : 'Approve new price'}
        </Button>
        <AlertDialog open={confirmationOpen} onOpenChange={onConfirmationChange}>
          <AlertDialogTrigger
            disabled={blocked}
            render={<Button type="button" variant="outline" className={`${focus} border-input text-danger hover:text-danger`} />}
          >
            {pendingAction === 'cancel' ? <Clock aria-hidden /> : <CircleX aria-hidden />}
            {pendingAction === 'cancel' ? 'Cancelling payout…' : 'Cancel and return funds'}
          </AlertDialogTrigger>
          <AlertDialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto rounded-md border p-4 shadow-[0_8px_24px_-8px_color-mix(in_srgb,var(--foreground)_25%,transparent)] ring-0 motion-reduce:animate-none">
            <AlertDialogHeader className="place-items-start text-left">
              <AlertDialogTitle className="text-lg/6 font-semibold">Cancel this payout?</AlertDialogTitle>
              <AlertDialogDescription className="text-pretty">
                All USDC in the payout vault goes back to the treasury. This cannot be undone.
              </AlertDialogDescription>
            </AlertDialogHeader>
            <AlertDialogFooter className="flex-row flex-wrap justify-end rounded-b-md bg-muted">
              <AlertDialogCancel className={`${focus} border-input`}>Keep payout</AlertDialogCancel>
              <AlertDialogAction type="button" variant="destructive" className={focus} onClick={decision.cancel}>
                Cancel payout
              </AlertDialogAction>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>
      </div>
      <PayoutDecisionNotice feedback={decision.feedback} ceiling={decision.ceiling} />
    </section>
  )
}
