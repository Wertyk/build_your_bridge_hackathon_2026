import { CircleAlert, CircleCheck, CircleX, Clock, Lock } from 'lucide-react'

import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogDescription,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from '@/components/ui/alert-dialog'
import { ReviewAlertDialogContent } from '@/components/ui/review-dialog'
import { QuoteCountdown } from '@/features/approve/components/QuoteCountdown'
import { Details } from '@/components/ui/details'
import { ceilingHelp, secondApprovalQuote } from '@/lib/approvals'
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
          <CircleCheck aria-hidden className="mt-0.5 size-4 shrink-0 text-foreground" />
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
  const { view, blocked, approveBlocked, review, pendingAction, confirmationOpen, onConfirmationChange } = decision
  if (!view.visible) return null
  const voteLabel = review && `New quote · ${review.quote} · Approved ceiling ${review.ceilingAfterApproval}`

  return (
    <section aria-labelledby="payout-decision-title" className="mt-4 space-y-3 border-y py-3">
      <h2 id="payout-decision-title" className="flex items-center gap-2 text-lg font-semibold">
        <CircleAlert aria-hidden className="size-4 shrink-0 text-warning" />
        Operator decision
      </h2>
      {(review?.reason ?? view.reason) && <p className="text-sm wrap-anywhere whitespace-pre-wrap text-warning">{review?.reason ?? view.reason}</p>}
      {review && (
        <div className="space-y-2 text-sm tabular-nums">
          {review.holderName && review.bankAtApproval && (
            <dl className="grid gap-2 sm:grid-cols-2">
              <div><dt className="text-xs text-muted-foreground">Bank name at approval</dt><dd className="wrap-anywhere">{review.bankAtApproval}</dd></div>
              <div><dt className="text-xs text-muted-foreground">Bank name now</dt><dd className="wrap-anywhere">{review.holderName}</dd></div>
            </dl>
          )}
          <p>{`Approved ceiling ${review.ceiling}`}</p>
          <p>{`New quote ${review.quote}${review.fiat ? ` for ${review.fiat}` : ''}`} <span className="font-medium">{review.difference}</span></p>
          <p>{`Ceiling after approval ${review.ceilingAfterApproval}`} <span className="text-muted-foreground">(quote + 2% margin)</span></p>
          <Details>
            <p>Approved ceiling {review.exactCeiling}</p>
            <p>Ceiling after approval {review.exactNextCeiling}</p>
          </Details>
          <p className="text-xs text-muted-foreground">{ceilingHelp}</p>
          {decision.waitingForSecondApproval && <p className="text-xs text-muted-foreground">{secondApprovalQuote}</p>}
          {decision.showCountdown && <QuoteCountdown countdown={decision.countdown} expiredText="Quote expired. After approval, Countersign takes a fresh quote and checks it against the ceiling." />}
          <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
            <p className="font-medium">Approvals: {review.quorum}{review.votes.length > 0 && ' —'}</p>
            {review.votes.length > 0 && (
              <ul aria-label="Votes on the new quote" className="flex flex-wrap gap-x-3 gap-y-1 text-xs text-muted-foreground">
                {review.votes.map((vote) => <li key={vote.operator} title={voteLabel || undefined}>{vote.operator} <time dateTime={vote.at}>{vote.time}</time></li>)}
                <li className="w-full font-medium">{voteLabel}</li>
              </ul>
            )}
          </div>
          {decision.showCountdown && decision.countdown?.expired && (
            <button type="button" className="text-info underline underline-offset-4" onClick={decision.retrySummary}>Refresh decision</button>
          )}
        </div>
      )}
      {!review && (decision.summaryFailed ? (
        <div className="space-y-2">
          <p role="alert" className="flex items-center gap-2 text-sm text-danger"><CircleAlert aria-hidden className="size-4 shrink-0" />Could not load the current decision.</p>
          <button type="button" className="text-sm text-info underline underline-offset-4" onClick={decision.retrySummary}>Refresh decision</button>
        </div>
      ) : <p role="status" className="flex items-center gap-2 text-xs text-muted-foreground"><Clock aria-hidden className="size-4 shrink-0" />Loading the current decision…</p>)}
      {decision.approvedByYou && <p role="status" className="flex items-start gap-2 text-sm"><CircleCheck aria-hidden className="size-4 shrink-0 text-foreground" />{decision.approvedByYou}</p>}
      {view.disabledReason && (
        <p className="flex items-start gap-2 text-sm text-muted-foreground">
          <Lock aria-hidden className="mt-0.5 size-4 shrink-0" />
          {view.disabledReason}
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        <Button type="button" variant={approveBlocked ? 'outline' : 'default'} className={focus} disabled={approveBlocked} onClick={decision.approve}>
          {pendingAction === 'reapprove' && <Clock aria-hidden />}
          {pendingAction === 'reapprove' ? 'Recording approval…' : review ? `Approve up to ${review.ceilingAfterApproval}` : 'Approve new quote'}
        </Button>
        {decision.switchOperator && (
          <Button type="button" className={focus} onClick={decision.switchOperator}>
            Switch operator
          </Button>
        )}
        <AlertDialog open={confirmationOpen} onOpenChange={onConfirmationChange}>
          <AlertDialogTrigger
            disabled={blocked}
            render={<Button type="button" variant="ghost" className={`${focus} text-danger hover:text-danger`} />}
          >
            {pendingAction === 'cancel' ? <Clock aria-hidden /> : <CircleX aria-hidden />}
            {pendingAction === 'cancel' ? 'Cancelling payout…' : 'Cancel and return funds'}
          </AlertDialogTrigger>
          <ReviewAlertDialogContent>
            <AlertDialogHeader className="place-items-start text-left">
              <AlertDialogTitle className="text-lg/6 font-semibold">Cancel this payout?</AlertDialogTitle>
              <AlertDialogDescription className="text-pretty">
                All USDC in the payout vault goes back to the treasury. This cannot be undone.
              </AlertDialogDescription>
            </AlertDialogHeader>
            <div className="flex flex-wrap justify-end gap-2 border-t pt-3">
              <AlertDialogCancel className={`${focus} border-input`}>Keep payout</AlertDialogCancel>
              <AlertDialogAction type="button" variant="destructive" className={focus} onClick={decision.cancel}>
                Cancel payout
              </AlertDialogAction>
            </div>
          </ReviewAlertDialogContent>
        </AlertDialog>
      </div>
      <PayoutDecisionNotice feedback={decision.feedback} ceiling={review ? undefined : decision.ceiling} />
    </section>
  )
}
