import { CircleAlert, Clock, FileText } from 'lucide-react'

import { PayoutBreadcrumb } from '@/components/payout-breadcrumb'
import { OperatorControls } from '@/features/operator/OperatorControls'
import { usePageTitle } from '@/lib/usePageTitle'
import { AppShell } from '@/components/app-shell/AppShell'
import { Alert, AlertTitle } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { PassportHeading, PaymentPassport } from '@/features/passport/components/PaymentPassport'
import { usePassport } from '@/features/passport/hooks/usePassport'

export function PassportPage({ payoutId }: { payoutId: string }) {
  const passport = usePassport(payoutId)
  const view = passport.status === 'ready' ? passport.view : undefined
  usePageTitle(view ? `Payment passport · ${view.invoiceNumber}` : 'Payment passport')

  return (
    <AppShell current="passports">
      <article className="w-full max-w-3xl px-4 pt-6 pb-8 md:px-6 md:pt-8 print:max-w-none print:p-0">
        <div className="mb-3 flex flex-wrap items-start justify-between gap-2 print:hidden">
          <PayoutBreadcrumb page="passport" invoice={view?.invoiceNumber} />
          <OperatorControls />
        </div>
        <PassportHeading view={view} />
        {passport.status === 'loading' && (
          <div role="status" className="space-y-3 border-y py-4 text-sm text-muted-foreground">
            <p className="flex items-center gap-2"><Clock aria-hidden className="size-4" />Loading payment passport…</p>
            <Skeleton aria-hidden className="h-6 w-40 motion-reduce:animate-none" />
            <Skeleton aria-hidden className="h-16 w-full motion-reduce:animate-none" />
          </div>
        )}
        {passport.status === 'empty' && (
          <p role="status" className="flex items-center gap-2 border-y py-4 text-sm text-muted-foreground">
            <FileText aria-hidden className="size-4 shrink-0" />No passport for this payout yet
          </p>
        )}
        {passport.status === 'error' && (
          <Alert variant="destructive" className="rounded-md">
            <CircleAlert aria-hidden />
            <AlertTitle>Could not load the payment passport.</AlertTitle>
            <div className="col-start-2 mt-2">
              <Button type="button" variant="outline" className="rounded-md border-input text-foreground" onClick={passport.retry}>Try again</Button>
            </div>
          </Alert>
        )}
        {passport.status === 'ready' && (
          <PaymentPassport view={passport.view} copyMessage={passport.copyMessage} onCopy={passport.copyReference} onCopyIdentifier={passport.copyIdentifier} onPrint={passport.print} />
        )}
      </article>
    </AppShell>
  )
}
