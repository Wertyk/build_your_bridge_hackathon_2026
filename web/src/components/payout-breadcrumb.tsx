export function PayoutBreadcrumb({ invoice }: { invoice?: string }) {
  return (
    <nav aria-label="Breadcrumb" className="mb-3 flex flex-wrap items-baseline gap-2 text-sm text-muted-foreground print:hidden">
      <a href="/app/batches" className="text-info underline underline-offset-4">Batches</a>
      {invoice && <><span aria-hidden>/</span><span aria-current="page">{invoice}</span></>}
    </nav>
  )
}
