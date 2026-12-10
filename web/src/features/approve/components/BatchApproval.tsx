import { CircleAlert, CircleCheck, Clock, FileText, Info, TriangleAlert, UserRound } from 'lucide-react'

import { Alert, AlertTitle } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from '@/components/ui/dialog'
import { Progress } from '@/components/ui/progress'
import { Skeleton } from '@/components/ui/skeleton'
import { DuplicateWarning } from '@/features/verdict/components/DuplicateWarning'

import type { useApproveBatch } from '../hooks/useApproveBatch'
import { StartPayoutButton, StartPayoutStatus } from './StartPayout'

type Approval = ReturnType<typeof useApproveBatch>
type Review = NonNullable<Approval['review']>

const dialogButton = 'rounded-md focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2'
const replayReason = 'Read-only replay — approvals need an operator in live mode.'

function BatchLoading() {
  return (
    <div role="status" className="space-y-3 border-y py-4">
      <p className="flex items-center gap-2 text-muted-foreground">
        <Clock className="size-4" aria-hidden />
        Preparing batch…
      </p>
      <div aria-hidden className="space-y-2">
        <Skeleton className="h-3 w-24 motion-reduce:animate-none" />
        <Skeleton className="h-4 w-2/3 motion-reduce:animate-none" />
      </div>
    </div>
  )
}

function BatchReview({ review, recorded }: { review: Review; recorded: boolean }) {
  const { invoices, quote, signatures } = review
  return (
    <>
      <section aria-label="Invoices" className="space-y-2">
        <h3 className="font-semibold">Invoices</h3>
        <ul className="divide-y border-y">
          {invoices.map((invoice) => (
            <li
              key={invoice.id}
              className="grid grid-cols-[minmax(0,1fr)_auto] items-end gap-x-3 gap-y-1 py-3"
            >
              <span className="col-span-2 font-mono text-xs break-all text-muted-foreground">
                {invoice.invoiceNumber}
              </span>
              <span className="min-w-0 wrap-anywhere">{invoice.supplier}</span>
              <span className="max-w-36 text-right font-medium tabular-nums wrap-anywhere">{invoice.amount}</span>
              {invoice.duplicateWarning && (
                <div className="col-span-2 mt-1">
                  <DuplicateWarning {...invoice.duplicateWarning} />
                </div>
              )}
            </li>
          ))}
        </ul>
        {invoices.length === 0 && (
          <p className="flex items-center gap-2 text-muted-foreground">
            <FileText className="size-4" aria-hidden />
            No invoices to review.
          </p>
        )}
      </section>

      <section aria-label="Approval details" className="space-y-2">
        <dl className="grid grid-cols-[minmax(0,1fr)_auto] items-baseline gap-x-3 gap-y-2 text-sm">
          <dt className="font-medium">Approvals</dt>
          <dd className="text-right font-semibold tabular-nums">{review.quorum}</dd>
          <dt className="font-medium">Ceiling</dt>
          <dd className="max-w-52 text-right font-semibold tabular-nums wrap-anywhere">{review.ceiling}</dd>
        </dl>
        {signatures.length > 0 && (
          <ul aria-label="Recorded approvals" className="divide-y border-y">
            {signatures.map((signature) => (
              <li key={JSON.stringify([signature.approver, signature.at])} className="flex flex-wrap items-center gap-x-2 gap-y-1 py-2">
                <UserRound className="size-4 shrink-0 text-muted-foreground" aria-hidden />
                <span className="min-w-0 font-medium wrap-anywhere">{signature.approver}</span>
                <time dateTime={signature.at} className="ml-auto text-xs text-muted-foreground tabular-nums">
                  {signature.label}
                </time>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section aria-label="Indicative quote" className="space-y-2 rounded-md border bg-muted p-3">
        <h3 className="font-semibold">Indicative quote</h3>
        {quote ? (
          <>
            <p className="flex flex-wrap items-baseline gap-x-2 gap-y-1 tabular-nums wrap-anywhere">
              <strong className="font-semibold">{quote.usdc}</strong>
              <span className="text-muted-foreground">for <span>{quote.fiat}</span></span>
            </p>
            {quote.countdown && !quote.countdown.expired ? (
              <Progress
                value={quote.countdown.value}
                max={quote.countdown.max}
                aria-label="Quote time remaining"
                aria-valuetext={quote.countdown.label}
                className="gap-1.5 [&_[data-slot=progress-indicator]]:bg-foreground [&_[data-slot=progress-indicator]]:motion-reduce:transition-none [&_[data-slot=progress-track]]:rounded-sm [&_[data-slot=progress-track]]:bg-border"
              >
                <span className="flex w-full items-center gap-2 text-xs text-muted-foreground">
                  <Clock className="size-4" aria-hidden />
                  Time remaining
                  <span className="ml-auto font-medium text-foreground tabular-nums">{quote.countdown.label}</span>
                </span>
              </Progress>
            ) : (
              <p className="flex items-start gap-2 text-xs text-muted-foreground">
                <Clock className="size-4 shrink-0" aria-hidden />
                {quote.countdown
                  ? recorded ? 'Quote expired.' : 'Quote expired — a fresh quote is taken after the vault is funded.'
                  : 'Quote expiry is unavailable.'}
              </p>
            )}
          </>
        ) : (
          <p className="flex items-start gap-2 text-muted-foreground">
            <Clock className="size-4 shrink-0" aria-hidden />
            A quote is taken after the vault is funded.
          </p>
        )}
      </section>

      {review.aboveCeiling && (
        <Alert className="rounded-md border-warning/35 bg-warning/5 text-warning">
          <TriangleAlert aria-hidden />
          <AlertTitle>The quote is above the approved ceiling. The batch goes back for approval.</AlertTitle>
        </Alert>
      )}
      {(review.invoiceDataMissing || review.hasBlockedInvoices) && (
        <Alert variant="destructive" className="rounded-md">
          <CircleAlert aria-hidden />
          <AlertTitle>This batch includes invoices that cannot be approved.</AlertTitle>
        </Alert>
      )}
      {review.multiInvoice && (
        <p className="flex items-start gap-2 text-muted-foreground">
          <Info aria-hidden className="size-4 shrink-0" />
          Payouts are available for single-invoice batches.
        </p>
      )}
    </>
  )
}

export function BatchApproval({ approval }: { approval: Approval }) {
  const { step, review } = approval
  const failed = step === 'create-error' || step === 'approve-error'
  const canRetry = failed && !approval.readOnly
  const showApprove = !approval.readOnly && review && (review.awaitingApproval || review.aboveCeiling)
  const { existingReview, recordedReview, payout } = approval
  if (approval.readOnly && !existingReview) return null

  return (
    <Dialog open={approval.open && !approval.suspended} onOpenChange={approval.setOpen} disablePointerDismissal={approval.pending}>
      {existingReview ? (
        <DialogTrigger render={<Button variant="outline" className={`${dialogButton} border-input`} />} disabled={!approval.canOpen}>
          Review approvals
        </DialogTrigger>
      ) : (
        <div className="mb-3 flex flex-wrap items-center justify-end gap-x-3 gap-y-2">
          <DialogTrigger render={<Button className={dialogButton} />} disabled={!approval.canOpen}>
            Approve batch
          </DialogTrigger>
        </div>
      )}
      <DialogContent
        showCloseButton={false}
        className="max-h-[calc(100dvh-2rem)] overflow-y-auto rounded-md border p-4 shadow-[0_8px_24px_-8px_color-mix(in_srgb,var(--foreground)_25%,transparent)] ring-0 sm:max-w-[34rem] sm:p-6"
      >
        <DialogHeader className="gap-1.5">
          <DialogTitle className="text-lg/6 font-semibold">
            {recordedReview ? 'Recorded batch approval' : 'Approve batch'}
          </DialogTitle>
          <DialogDescription>
            {approval.readOnly ? (
              <span className="flex items-center gap-2">
                <Info className="size-4" aria-hidden />
                {replayReason}
              </span>
            ) : 'Review the invoices and the USDC ceiling before you approve.'}
          </DialogDescription>
        </DialogHeader>

        {step === 'creating' && <BatchLoading />}
        {review && <BatchReview review={review} recorded={recordedReview} />}

        {failed && (
          <Alert variant="destructive" className="rounded-md">
            <CircleAlert aria-hidden />
            <AlertTitle>{approval.error}</AlertTitle>
          </Alert>
        )}
        {step === 'approving' && (
          <p role="status" className="flex items-center gap-2 text-muted-foreground">
            <Clock className="size-4" aria-hidden />
            Recording approval…
          </p>
        )}
        {step === 'signed' && review && !review.aboveCeiling && (
          <p role="status" className="flex items-center gap-2 font-medium">
            <CircleCheck className="size-4 shrink-0 text-success" aria-hidden />
            {review.approvalConfirmation}
          </p>
        )}
        {payout && <StartPayoutStatus payout={payout} />}

        <div className="flex flex-wrap justify-end gap-2 border-t pt-3">
          <DialogClose
            render={<Button variant="ghost" className={dialogButton} />}
            disabled={approval.pending}
          >
            {recordedReview || step === 'signed' ? 'Close' : 'Cancel'}
          </DialogClose>
          {approval.switchOperator && (
            <Button type="button" variant="outline" className={`${dialogButton} border-input`} onClick={approval.switchOperator}>
              Switch operator
            </Button>
          )}
          {canRetry ? (
            <Button className={dialogButton} onClick={approval.retry}>Try again</Button>
          ) : showApprove && (
            <Button className={dialogButton} onClick={approval.approve} disabled={!approval.canApprove}>
              Approve
            </Button>
          )}
          {payout && <StartPayoutButton payout={payout} />}
        </div>
      </DialogContent>
    </Dialog>
  )
}
