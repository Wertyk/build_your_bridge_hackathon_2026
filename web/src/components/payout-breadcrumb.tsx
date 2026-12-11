export function PayoutBreadcrumb({ invoice, page = 'payout' }: { invoice?: string; page?: 'payout' | 'passport' }) {
  const passport = page === 'passport'
  return (
    <nav aria-label="Breadcrumb" className="flex flex-wrap items-baseline gap-2 text-sm text-muted-foreground print:hidden">
      <a href={passport ? '/app/passports' : '/app/batches'} className="text-info underline underline-offset-4">
        {passport ? 'Passports' : 'Batches'}
      </a>
      {invoice && <><span aria-hidden>/</span><span aria-current={passport ? 'page' : undefined}>{invoice}</span></>}
      {!passport && <><span aria-hidden>/</span><span aria-current="page">Payout</span></>}
    </nav>
  )
}
