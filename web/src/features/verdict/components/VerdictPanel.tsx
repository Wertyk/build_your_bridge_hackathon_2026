import type { CSSProperties, ReactNode } from 'react'
import { CircleAlert, Copy, EyeOff, ShieldX } from 'lucide-react'

import { Details } from '@/components/ui/details'
import { OutcomeBadge } from '@/components/outcome-badge'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { outcomeMeta } from '@/lib/outcomes'
import type { AccountView, VerdictView } from '../model'
import { DuplicateWarning } from './DuplicateWarning'

const display: CSSProperties = { fontFamily: 'var(--font-heading)' }
const code: CSSProperties = { fontFamily: 'var(--font-mono)' }

type Segment = VerdictView['invoiceSegments'][number]

function MarkedName({ segments, tone, empty = 'No name returned' }: { segments: Segment[]; tone: string; empty?: string }) {
  if (segments.length === 0) {
    return <span className="text-muted-foreground">{empty}</span>
  }
  return (
    <>
      {segments.map((segment, index) =>
        segment.kind === 'equal' ? (
          <span key={index}>{segment.text}</span>
        ) : (
          <mark
            key={index}
            className="rounded-[2px] px-[1px] text-inherit underline decoration-2 underline-offset-4"
            style={{
              background: `color-mix(in oklab, ${tone} 14%, transparent)`,
              textDecorationColor: tone,
            }}
          >
            {segment.text}
          </mark>
        ),
      )}
    </>
  )
}

function Account({ account }: { account: AccountView }) {
  return (
    <span style={code} className="text-xs">
      {account.bankBin} {account.account}
    </span>
  )
}

function BlockedField({ verdict }: { verdict: VerdictView }) {
  return (
    <div
      className="px-4 py-3 text-white motion-safe:animate-[verdict-reveal_220ms_cubic-bezier(0.16,1,0.3,1)]"
      style={{ background: 'var(--danger)' }}
    >
      <h2
        className="flex items-center gap-2.5 text-[2.5rem] leading-none font-extrabold tracking-[-0.03em]"
        style={{ ...display, fontStretch: 'var(--display-stretch)' }}
      >
        <ShieldX className="size-8 shrink-0" strokeWidth={2.25} aria-hidden />
        Blocked
      </h2>
      <p className="mt-2 text-sm leading-snug">{verdict.sentence}</p>
    </div>
  )
}

function PassableHeader({ verdict }: { verdict: VerdictView }) {
  return (
    <div className="space-y-2 border-b px-4 py-3">
      <div className="flex flex-wrap items-center gap-2">
        <OutcomeBadge outcome={verdict.outcome} />
        <span className="text-xs text-muted-foreground">{verdict.lifecycle.verdictCaption}</span>
        {verdict.lifecycle.record && (
          <>
            <span aria-hidden className="text-xs text-muted-foreground">·</span>
            <a className="inline-flex min-h-11 items-center text-xs text-info underline underline-offset-4 md:min-h-0" href={verdict.lifecycle.record.href}>
              {verdict.lifecycle.record.label}
            </a>
          </>
        )}
      </div>
      <h2 className="text-lg leading-snug font-semibold tracking-[-0.01em]" style={display}>
        {verdict.sentence}
      </h2>
    </div>
  )
}

function Fact({ term, children, danger }: { term: string; children: ReactNode; danger?: boolean }) {
  return (
    <div className="contents">
      <dt className={danger ? 'font-medium text-danger' : 'text-muted-foreground'}>{term}</dt>
      <dd className={`text-right ${danger ? 'text-danger' : ''}`}>{children}</dd>
    </div>
  )
}

export function VerdictPanel({ verdict, sandbox = false, showIdentity = true, onCopyEvidence, copyMessage }: {
  verdict: VerdictView; sandbox?: boolean; showIdentity?: boolean; onCopyEvidence?: () => void; copyMessage?: string
}) {
  const tone = outcomeMeta[verdict.outcome].tone
  return (
    <section aria-label={`Verification of ${verdict.accessibleName}`} className="bg-background">
      {showIdentity && (
        <p className="border-b px-4 py-2 text-sm text-muted-foreground">
          <span className={verdict.hasInvoiceNumber ? 'font-mono text-xs' : undefined}>{verdict.invoiceNumber}</span> · {verdict.supplier}
        </p>
      )}
      {verdict.blocked ? <BlockedField verdict={verdict} /> : <PassableHeader verdict={verdict} />}

      <div className="space-y-6 px-4 pt-4 pb-5">
        {verdict.duplicateWarning && <DuplicateWarning {...verdict.duplicateWarning} />}
        <div className="grid gap-x-6 gap-y-3 sm:grid-cols-2">
          <div className="space-y-1">
            <p className="text-xs font-medium text-muted-foreground">On the invoice</p>
            <p className="text-xl leading-tight font-semibold tracking-[-0.01em]" style={display}>
              <MarkedName segments={verdict.invoiceSegments} tone={tone} empty="No name on the invoice" />
            </p>
          </div>
          <div className="space-y-1">
            <p className="text-xs font-medium text-muted-foreground">At the bank</p>
            <p className="text-xl leading-tight font-semibold tracking-[-0.01em]" style={display}>
              <MarkedName segments={verdict.bankSegments} tone={tone} />
            </p>
          </div>
        </div>

        {(verdict.bankNameFact || verdict.blockedGuidance) && (
          <div className="space-y-2 text-sm">
            {verdict.bankNameFact && <p>{verdict.bankNameFact}</p>}
            {verdict.blockedGuidance && <p className="font-medium">{verdict.blockedGuidance}</p>}
          </div>
        )}

        <dl className="grid grid-cols-[auto_1fr] items-baseline gap-x-4 gap-y-2 border-t pt-4 text-xs">
          <Fact term="Account in this QR" danger={verdict.accountNotOnFile}>
            <Account account={verdict.qrAccount} />
            {verdict.accountNotOnFile && <span className="ml-2 font-medium">not on file</span>}
          </Fact>
          {verdict.registeredAccounts.length > 0 ? (
            <Fact term="On file for this supplier">
              <span className="inline-flex flex-col items-end gap-0.5">
                {verdict.registeredAccounts.map((account) => (
                  <Account key={`${account.bankBin}-${account.account}`} account={account} />
                ))}
              </span>
            </Fact>
          ) : null}
          <Fact term="Amount (VND)">{verdict.amount}</Fact>
        </dl>
        {verdict.blocked && onCopyEvidence && (
          <div className="flex flex-wrap items-center gap-2">
            <Button type="button" variant="outline" className="border-input" onClick={onCopyEvidence}><Copy aria-hidden />Copy evidence</Button>
            {copyMessage && <p role="status" className="text-xs text-muted-foreground">{copyMessage}</p>}
          </div>
        )}

        {verdict.injectedText.length > 0 ? (
          <div className="-mx-4 space-y-3 bg-muted px-4 py-4">
            <h3 className="text-sm font-semibold">Text found in the PDF</h3>
            {verdict.injectedText.map((item, index) => (
              <figure key={index} className="space-y-1.5">
                <figcaption className="flex items-center gap-2 text-xs">
                  <span className="inline-flex items-center gap-1 font-medium">
                    <EyeOff className="size-3.5" aria-hidden />
                    Ignored
                  </span>
                  <span className="text-muted-foreground">Page {item.page}</span>
                </figcaption>
                <blockquote className="max-w-[60ch] text-sm">“{item.text}”</blockquote>
              </figure>
            ))}
            <p className="max-w-[60ch] text-xs text-muted-foreground">
              Countersign never takes payment instructions from invoice text. The account comes from the QR code and
              the name from the bank.
            </p>
          </div>
        ) : null}

        <div className="space-y-1">
          <p className="text-xs text-muted-foreground">Name from the bank via Gaian{sandbox && ' (sandbox)'}</p>
          <Details className="text-xs text-muted-foreground">
            <p>Gaian returns the holder name from its <code>parseQr</code> endpoint.</p>
            {sandbox && <p className="mt-1">Sandbox: Gaian returns one fixed holder name. The comparison and the blocking rule are the production ones.</p>}
          </Details>
        </div>
      </div>
    </section>
  )
}

export function VerdictPanelSkeleton() {
  return (
    <section aria-label="Loading verification" aria-busy="true" className="bg-background">
      <div className="space-y-2 px-4 py-3">
        <Skeleton className="h-10 w-48 rounded-[var(--radius)]" />
        <Skeleton className="h-4 w-72 max-w-full rounded-[var(--radius)]" />
      </div>
      <div className="grid gap-x-6 gap-y-3 px-4 pt-4 sm:grid-cols-2">
        <Skeleton className="h-12 rounded-[var(--radius)]" />
        <Skeleton className="h-12 rounded-[var(--radius)]" />
      </div>
      <p className="px-4 pt-3 pb-5 text-xs text-muted-foreground">Asking the bank who owns this account…</p>
    </section>
  )
}

export function VerdictNotFound() {
  return (
    <section className="space-y-2 bg-background px-4 py-4">
      <div role="status" className="space-y-1">
        <h2 className="flex items-center gap-2 text-base font-semibold">
          <CircleAlert aria-hidden className="size-4 shrink-0" />
          Invoice not found
        </h2>
        <p className="text-sm text-muted-foreground">The link may be wrong or the invoice was removed.</p>
      </div>
      <a href="/app/" className="inline-flex min-h-11 items-center text-sm text-info underline underline-offset-4 md:min-h-8">
        Back to the Inbox
      </a>
    </section>
  )
}

export function VerdictError({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <section aria-label="Verification unavailable" className="space-y-3 bg-background px-4 py-4">
      <p role="alert" className="text-sm">
        {message} Nothing was paid. Try again, or reopen the invoice from the inbox.
      </p>
      <Button variant="outline" onClick={onRetry}>
        Try again
      </Button>
    </section>
  )
}
