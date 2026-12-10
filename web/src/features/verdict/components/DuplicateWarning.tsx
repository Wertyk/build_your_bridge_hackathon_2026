import { TriangleAlert } from 'lucide-react'

export function DuplicateWarning({ invoiceUrl, reason }: { invoiceUrl: string; reason: string }) {
  const invoiceId = /^\/api\/invoices\/([^/?#]+)$/.exec(invoiceUrl)?.[1]
  return (
    <p className="flex items-start gap-2 text-sm wrap-anywhere">
      <TriangleAlert aria-hidden className="mt-0.5 size-4 shrink-0 text-warning" />
      <span>
        {reason}{' '}
        {invoiceId && (
          <a
            href={`/app/invoices/${encodeURIComponent(invoiceId)}`}
            className="rounded-sm font-medium text-info underline underline-offset-4 focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2"
          >
            Earlier invoice
          </a>
        )}
      </span>
    </p>
  )
}
