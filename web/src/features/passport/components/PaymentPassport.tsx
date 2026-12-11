import { Copy, Download, Printer, UserRound } from 'lucide-react'
import { Fragment, type ReactNode } from 'react'

import { OutcomeBadge } from '@/components/outcome-badge'
import { PaidConfirmation } from '@/components/paid-confirmation'
import { TransactionLink } from '@/components/transaction-link'
import { Details } from '@/components/ui/details'
import { Button, buttonVariants } from '@/components/ui/button'
import { Separator } from '@/components/ui/separator'

import type { PassportView } from '../hooks/usePassport'

const heading = 'mb-2 text-base font-semibold'
const code = 'font-mono text-xs wrap-anywhere'
const outlineButton = 'rounded-md border-input focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2'

export function PassportHeading({ view }: { view?: PassportView }) {
  return (
    <header className="mb-3">
      <h1 className="text-2xl leading-[1.15] font-bold tracking-[-0.02em] wrap-anywhere [font-stretch:var(--headline-stretch)]">Payment passport</h1>
      {view && <p className="mt-2 text-sm text-muted-foreground">{view.invoiceNumber} · {view.supplier}</p>}
    </header>
  )
}

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs font-medium text-muted-foreground">{label}</dt>
      <dd className="mt-0.5 min-w-0 wrap-anywhere">{children}</dd>
    </div>
  )
}

export function PaymentPassport({ view, copyMessage, onCopy, onCopyIdentifier, onPrint }: {
  view: PassportView
  copyMessage?: string
  onCopy: () => void
  onCopyIdentifier: () => void
  onPrint: () => void
}) {
  return (
    <div className="space-y-4 text-sm print:space-y-3">
      <PaidConfirmation fiat={view.fiat} holder={view.holder} time={view.paidTime} timeSource={view.timeSource} />
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1 tabular-nums">
        <strong className="text-xl font-semibold">{view.fiat}</strong>
        <span className="font-medium text-muted-foreground">{view.usdc}</span>
      </div>

      <Separator />
      <div className="grid gap-x-8 gap-y-4 sm:grid-cols-2 print:grid-cols-2">
        <section className="min-w-0 break-inside-avoid">
          <div className="mb-2 flex flex-wrap items-center gap-x-3 gap-y-1">
            <h2 className="text-base font-semibold">Payee verification</h2>
            <OutcomeBadge outcome={view.payee.outcome} />
          </div>
          <dl className="space-y-2">
            <Field label="On the invoice">{view.payee.invoiceName || 'No name on the invoice'}</Field>
            <Field label="At the bank">{view.payee.bankName ?? '—'}</Field>
          </dl>
        </section>
        <section className="min-w-0 break-inside-avoid">
          <h2 className={heading}>Approvals</h2>
          {view.approvals.length === 0 ? <p className="text-muted-foreground">No approvals recorded.</p> : (
            <ul className="space-y-2">
              {view.approvals.map(({ approver, at, label, sourceLabel }) => (
                <li key={JSON.stringify([approver, at, sourceLabel])} className="flex items-start gap-2">
                  <UserRound aria-hidden className="mt-0.5 size-4 shrink-0 text-muted-foreground" />
                  <div className="min-w-0 wrap-anywhere">
                    <span className="block font-medium">{approver}</span>
                    <div className="flex flex-wrap gap-x-3 gap-y-1 text-xs text-muted-foreground">
                      <time dateTime={at} className="tabular-nums">{label}</time>
                      <span>{sourceLabel}</span>
                    </div>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>

      <Separator />
      <section className="break-inside-avoid">
        <h2 className={heading}>Stellar transactions</h2>
        <dl className="grid gap-x-8 gap-y-2 sm:grid-cols-2 print:grid-cols-2">
          <Field label="Treasury → vault"><TransactionLink {...view.treasuryToVault} /></Field>
          <Field label="Vault → Gaian"><TransactionLink {...view.vaultToGaian} /></Field>
          {view.remainder && (
            <Field label="Returned to treasury">
              <span className="tabular-nums">{view.remainder.amount}</span>
              {view.remainder.hash && <> · <TransactionLink hash={view.remainder.hash} url={view.remainder.url} /></>}
            </Field>
          )}
          <Field label="Memo"><code className={code}>{view.memo ?? '—'}</code></Field>
          <Field label="Gaian order ID"><code className={code}>{view.orderId}</code></Field>
        </dl>
      </section>

      <Separator />
      <div className="grid gap-x-8 gap-y-4 sm:grid-cols-2 print:grid-cols-2">
        <section className="min-w-0 break-inside-avoid">
          <h2 className={heading}>Exchange rate</h2>
          {view.fx.absence && <p className="mb-1 text-muted-foreground">{view.fx.absence}</p>}
          <dl className="space-y-2 tabular-nums">
            {view.fx.gaian && <Field label="Gaian rate">{view.fx.gaian}</Field>}
            <Field label={view.fx.effectiveLabel}>{view.fx.effective}</Field>
            {!view.fx.absence && (
              <>
                <Field label="Reflector rate">{view.fx.reflector ?? '—'}</Field>
                <Field label="Reflector observed at">
                  {view.fx.at ? <time dateTime={view.fx.at}>{view.fx.observed}</time> : '—'}
                </Field>
                <Field label={view.fx.spreadLabel}>{view.fx.spread ?? '—'}</Field>
              </>
            )}
          </dl>
        </section>
        <section className="min-w-0 break-inside-avoid">
          <h2 className={heading}>Status sources</h2>
          <dl className="space-y-2">
            <Field label="Stellar">{view.statusSources.stellar}</Field>
            <Field label="Gaian">{view.statusSources.gaian}</Field>
          </dl>
        </section>
      </div>

      <Separator />
      <dl className="grid gap-x-8 gap-y-2 sm:grid-cols-2 print:grid-cols-2">
        {view.sharedId ? (
          <Field label="Invoice QR hash and payout ID">
            <div className="flex flex-wrap items-center gap-x-2">
              <TransactionLink hash={view.invoiceHash} />
              <Button type="button" variant="ghost" className="print:hidden" onClick={onCopyIdentifier}>
                <Copy aria-hidden />Copy identifier
              </Button>
            </div>
          </Field>
        ) : (
          <>
            <Field label="Invoice QR hash"><TransactionLink hash={view.invoiceHash} /></Field>
            <Field label="Payout ID"><code className={code}>{view.payoutId}</code></Field>
          </>
        )}
      </dl>
      <Details className="text-xs text-muted-foreground print:hidden">
        <pre className="mt-2 overflow-auto rounded-md border bg-muted p-3 font-mono">{view.details}</pre>
      </Details>

      <section className="break-inside-avoid border-y bg-muted px-3 py-3 print:bg-background print:px-0">
        <div className="mb-1 flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-semibold">Reference line</h2>
          <Button type="button" variant="outline" className={`${outlineButton} print:hidden`} onClick={onCopy}>
            <Copy aria-hidden />Copy reference
          </Button>
        </div>
        <p className="max-w-[80ch] overflow-x-auto font-mono text-xs leading-relaxed">
          <code>{view.referenceParts.map((part, index) => (
            <Fragment key={index}>
              <span className="whitespace-nowrap">{part}{index < view.referenceParts.length - 1 && ' · '}</span>
              {index < view.referenceParts.length - 1 && <wbr />}
            </Fragment>
          ))}</code>
        </p>
      </section>
      {copyMessage && <p role="status" className="text-xs text-muted-foreground print:hidden">{copyMessage}</p>}
      <div className="flex flex-wrap gap-2 print:hidden">
        {view.csv && (
          <a href={view.csv.url} download={view.csv.filename} className={buttonVariants({ className: 'rounded-md focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2' })}>
            <Download aria-hidden />Download CSV
          </a>
        )}
        <Button type="button" variant="outline" className={outlineButton} onClick={onPrint}><Printer aria-hidden />Print</Button>
      </div>
    </div>
  )
}
