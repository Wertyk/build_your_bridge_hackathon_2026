import { CircleAlert, Clock, FileText } from 'lucide-react'

import { AppShell } from '@/components/app-shell/AppShell'
import { Alert, AlertTitle } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { OperatorControls } from '@/features/operator/OperatorControls'
import { PassportTable } from '@/features/passport/components/PassportTable'
import { usePassports } from '@/features/passport/hooks/usePassports'
import { usePageTitle } from '@/lib/usePageTitle'

export function PassportsPage() {
  const passports = usePassports()
  usePageTitle('Passports')

  return (
    <AppShell current="passports">
      <div className="px-4 pt-6 pb-8 md:px-6 md:pt-8">
        <header className="mb-4 flex flex-wrap items-center justify-between gap-x-6 gap-y-3">
          <h1 className="text-2xl leading-[1.15] font-bold tracking-[-0.02em] [font-stretch:var(--headline-stretch)]">Passports</h1>
          <OperatorControls />
        </header>
        {passports.status === 'loading' && (
          <p role="status" className="flex items-center gap-2 border-y py-4 text-sm text-muted-foreground"><Clock aria-hidden className="size-4" />Loading passports…</p>
        )}
        {passports.status === 'empty' && (
          <p role="status" className="flex items-center gap-2 border-y py-4 text-sm text-muted-foreground"><FileText aria-hidden className="size-4" />No payment passports yet.</p>
        )}
        {passports.status === 'error' && (
          <Alert variant="destructive" className="rounded-md">
            <CircleAlert aria-hidden />
            <AlertTitle>Could not load passports.</AlertTitle>
            <div className="col-start-2 mt-2"><Button variant="outline" type="button" onClick={passports.retry}>Try again</Button></div>
          </Alert>
        )}
        {passports.status === 'ready' && <PassportTable rows={passports.rows} />}
      </div>
    </AppShell>
  )
}
