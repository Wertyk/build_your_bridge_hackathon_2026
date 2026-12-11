import { CircleAlert, CircleCheck, Clock, FileText, Info, TriangleAlert, UserRound } from 'lucide-react'
import { useRef } from 'react'

import { Alert, AlertTitle } from '@/components/ui/alert'
import { OutcomeBadge } from '@/components/outcome-badge'
import { ReviewDialogContent } from '@/components/ui/review-dialog'
import { Details } from '@/components/ui/details'
import { batchSecondApprovalQuote, ceilingHelp } from '@/lib/approvals'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogClose,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from '@/components/ui/dialog'
import { Skeleton } from '@/components/ui/skeleton'
import { DuplicateWarning } from '@/features/verdict/components/DuplicateWarning'

import type { useApproveBatch } from '../hooks/useApproveBatch'
import { BatchRowRecords } from './BatchRowRecords'
import { QuoteCountdown } from './QuoteCountdown'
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

function BatchReview({ review, recorded, quoteValidUntil }: { review: Review; recorded: boolean; quoteValidUntil: string | null }) {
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
              <span className={`col-span-2 text-xs wrap-anywhere text-muted-foreground ${invoice.hasInvoiceNumber ? 'font-mono' : ''}`}>
                {invoice.invoiceNumber}
              </span>
              <span className="min-w-0 wrap-anywhere">{invoice.supplier}</span>
              <span className="max-w-36 text-right font-medium tabular-nums wrap-anywhere">{invoice.amount}</span>
              <div className="col-span-2 flex flex-wrap items-center gap-x-3 gap-y-1">
                <OutcomeBadge outcome={invoice.outcome} />
                <span className="text-xs text-muted-foreground">{invoice.reviewReason}</span>
              </div>
              <p className="col-span-2 text-xs text-muted-foreground">At the bank · {invoice.bankName ?? 'No name returned'}</p>
              {invoice.record && (
                <div className="col-span-2"><BatchRowRecords record={invoice.record} invoice={invoice.accessibleName} /></div>
              )}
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
          <dt className="font-medium">USDC ceiling</dt>
          <dd className="max-w-52 text-right font-semibold tabular-nums wrap-anywhere">{review.ceiling}</dd>
        </dl>
        <p className="text-xs text-muted-foreground">{ceilingHelp}</p>
        <Details><p className="text-xs text-muted-foreground">USDC ceiling {review.exactCeiling}</p></Details>
        {signatures.length > 0 && (
          <ul aria-label="Recorded approvals" className="divide-y border-y">
            {signatures.map((signature) => (
              <li key={JSON.stringify([signature.approver, signature.at])} className="flex flex-wrap items-center gap-x-2 gap-y-1 py-2">
                <UserRound className="size-4 shrink-0 text-muted-foreground" aria-hidden />
                <span className="min-w-0 font-medium wrap-anywhere">{signature.approver}</span>
                <time dateTime={signature.at} className="ml-auto text-xs text-muted-foreground tabular-nums">
                  {signature.label}
                </time>
                <span className="w-full pl-6 text-xs text-muted-foreground">{signature.kind}</span>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section aria-label="Indicative quote" className="space-y-2 rounded-md border bg-muted p-3">
        <h3 className="font-semibold">{recorded ? 'Recorded quote' : 'Indicative quote'}</h3>
        {quote ? (
          <>
            <p className="flex flex-wrap items-baseline gap-x-2 gap-y-1 tabular-nums wrap-anywhere">
              <strong className="font-semibold">{quote.usdc}</strong>
              <span className="text-muted-foreground">for <span>{quote.fiat}</span></span>
            </p>
            {recorded ? (
              <p className="flex items-start gap-2 text-xs text-muted-foreground">
                <Clock aria-hidden className="size-4 shrink-0" />
                {`Quote at approval${quoteValidUntil ? `, valid until ${quoteValidUntil}` : ''}. Each payout took a fresh quote after its vault was funded.`}
              </p>
            ) : review.awaitingApproval && !review.awaitingSecondApproval && (
              <QuoteCountdown countdown={quote.countdown} expiredText="Quote expired. A fresh quote is taken after the vault is funded." />
            )}
          </>
        ) : (recorded || !review.awaitingSecondApproval) && (
          <p className="flex items-start gap-2 text-muted-foreground">
            <Clock className="size-4 shrink-0" aria-hidden />
            A quote is taken after the vault is funded.
          </p>
        )}
        {!recorded && review.awaitingSecondApproval && <p className="text-xs text-muted-foreground">{batchSecondApprovalQuote}</p>}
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
    </>
  )
}

export function BatchApproval({ approval, selectionLabel }: { approval: Approval; selectionLabel?: string }) {
  const { step, review } = approval
  const failed = step === 'create-error' || step === 'approve-error'
  const canRetry = failed && !approval.readOnly
  const showApprove = !approval.readOnly && review && (review.awaitingApproval || review.aboveCeiling)
  const { existingReview, recordedReview, payout } = approval
  // A recorded review has no action to start on: focus the dialog itself, not its first link.
  const popup = useRef<HTMLDivElement>(null)
  if (approval.readOnly && !existingReview) return null

  return (
    <Dialog open={approval.open && !approval.suspended} onOpenChange={approval.setOpen} disablePointerDismissal={approval.pending}>
      {existingReview ? (
        <DialogTrigger render={<Button variant="outline" className={`${dialogButton} border-input`} />} disabled={!approval.canOpen}>
          Review approvals
        </DialogTrigger>
      ) : (
        <div className="mb-3 flex flex-wrap items-center justify-end gap-x-3 gap-y-2">
          <span id="batch-selection" className="text-xs text-muted-foreground">{selectionLabel}</span>
          <DialogTrigger aria-describedby="batch-selection" render={<Button variant={approval.open || approval.suspended || !approval.canOpen ? 'outline' : 'default'} className={dialogButton} />} disabled={!approval.canOpen}>
            Approve batch
          </DialogTrigger>
        </div>
      )}
      <ReviewDialogContent ref={popup} initialFocus={recordedReview ? popup : undefined} className="sm:max-w-[34rem]">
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
        {review && <BatchReview review={review} recorded={recordedReview} quoteValidUntil={approval.quoteValidUntil} />}

        {(failed || step === 'conflict') && (
          <Alert variant="destructive" className="rounded-md">
            <CircleAlert aria-hidden />
            <AlertTitle>{approval.error}</AlertTitle>
            {approval.conflictLinks.map(({ href, label }) => (
              <a key={href} href={href} className="col-start-2 text-info underline underline-offset-4">{label}</a>
            ))}
          </Alert>
        )}
        {step === 'approving' && (
          <p role="status" className="flex items-center gap-2 text-muted-foreground">
            <Clock className="size-4" aria-hidden />
            Recording approval…
          </p>
        )}
        {step === 'signed' && review && !review.aboveCeiling && !approval.voteStatus && (
          <p role="status" className="flex items-center gap-2 font-medium">
            <CircleCheck className="size-4 shrink-0 text-success" aria-hidden />
            {review.approvalConfirmation}
          </p>
        )}
        {approval.voteStatus && <p role="status" className="flex items-start gap-2 text-sm"><CircleCheck aria-hidden className="size-4 shrink-0 text-foreground" />{approval.voteStatus}</p>}
        <p role="status" className="empty:hidden text-xs text-muted-foreground">{approval.switchNotice}</p>
        {payout && <StartPayoutStatus payout={payout} />}

        <div className="flex flex-wrap justify-end gap-2 border-t pt-3">
          <DialogClose
            render={<Button variant="ghost" className={dialogButton} />}
            disabled={approval.pending}
          >
            {!recordedReview && step !== 'signed' && ((showApprove && approval.canApprove) || canRetry) ? 'Cancel' : 'Close'}
          </DialogClose>
          {approval.switchOperator && (
            <Button type="button" className={dialogButton} onClick={approval.switchOperator}>
              Switch operator
            </Button>
          )}
          {canRetry ? (
            <Button className={dialogButton} onClick={approval.retry}>Try again</Button>
          ) : showApprove && (
            <Button variant={approval.canApprove ? 'default' : 'outline'} className={dialogButton} onClick={approval.approve} disabled={!approval.canApprove}>
              {approval.approveLabel}
            </Button>
          )}
          {payout && <StartPayoutButton payout={payout} />}
        </div>
      </ReviewDialogContent>
    </Dialog>
  )
}
