import { CircleCheck, Copy, Download, ExternalLink, Printer, UserRound } from 'lucide-react'
import type { ReactNode } from 'react'

import { OutcomeBadge } from '@/components/outcome-badge'
import { Badge } from '@/components/ui/badge'
import { Button, buttonVariants } from '@/components/ui/button'
import { Separator } from '@/components/ui/separator'

import type { PassportView } from '../hooks/usePassport'

const heading = 'mb-2 text-base font-semibold'
const code = 'font-mono text-xs wrap-anywhere'
const outlineButton = 'rounded-md border-input focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2'

export function PassportHeading({ completed = false }: { completed?: boolean }) {
  return (
    <header className="mb-3 flex flex-wrap items-center justify-between gap-2">
      <h1 className="text-2xl leading-[1.15] font-bold tracking-[-0.02em] [font-stretch:var(--headline-stretch)]">Payment passport</h1>
      {completed && (
        <Badge variant="outline" className="h-6 rounded-md border-success/35 bg-success/10 text-success">
          <CircleCheck aria-hidden />Completed
        </Badge>
      )}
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

function Transaction({ value }: { value: PassportView['treasuryToVault'] }) {
  return value.url ? (
    <a
      aria-label={value.hash}
      title={value.hash}
      href={value.url}
      target="_blank"
      rel="noopener noreferrer"
      className={`${code} inline-flex items-center gap-1.5 rounded-sm text-info underline decoration-info/40 underline-offset-4 hover:decoration-info focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 print:text-foreground print:no-underline`}
    >
      {value.shortHash}
      <ExternalLink aria-hidden className="size-3 shrink-0 print:hidden" />
    </a>
  ) : <code className={code} title={value.hash}>{value.shortHash}</code>
}

export function PaymentPassport({ view, copyMessage, onCopy, onPrint }: {
  view: PassportView
  copyMessage?: string
  onCopy: () => void
  onPrint: () => void
}) {
  return (
    <div className="space-y-4 text-sm print:space-y-3">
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
            <Field label="On the invoice">{view.payee.invoiceName}</Field>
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
          <Field label="Treasury → vault"><Transaction value={view.treasuryToVault} /></Field>
          <Field label="Vault → Gaian"><Transaction value={view.vaultToGaian} /></Field>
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
            <Field label="Gaian rate">{view.fx.gaian ?? '—'}</Field>
            {!view.fx.absence && (
              <>
                <Field label="Reflector rate">{view.fx.reflector ?? '—'}</Field>
                <Field label="Reflector observed at">
                  {view.fx.at ? <time dateTime={view.fx.at}>{view.fx.observed}</time> : '—'}
                </Field>
                <Field label="Spread">{view.fx.spread ?? '—'}</Field>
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
        <Field label="Invoice QR hash"><code className={code}>{view.invoiceHash}</code></Field>
        <Field label="Payout ID"><code className={code}>{view.payoutId}</code></Field>
      </dl>
      <details className="text-xs text-muted-foreground print:hidden">
        <summary className="w-fit cursor-pointer rounded-sm font-medium focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2">Details</summary>
        <pre className="mt-2 overflow-auto rounded-md border bg-muted p-3 font-mono">{view.details}</pre>
      </details>

      <section className="break-inside-avoid border-y bg-muted px-3 py-3 print:bg-background print:px-0">
        <div className="mb-1 flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-semibold">Reference line</h2>
          <Button type="button" variant="outline" className={`${outlineButton} print:hidden`} onClick={onCopy}>
            <Copy aria-hidden />Copy reference
          </Button>
        </div>
        <p className={code}><code>{view.referenceLine}</code></p>
        {copyMessage && <p role="status" className="mt-2 text-xs text-muted-foreground print:hidden">{copyMessage}</p>}
      </section>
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
