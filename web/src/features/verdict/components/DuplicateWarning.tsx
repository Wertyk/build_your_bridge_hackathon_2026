import { TriangleAlert } from 'lucide-react'

import { TransactionLink } from '@/components/transaction-link'
import { useAppMode } from '@/features/demo/hooks/useAppMode'
import { stellarTransactionUrl } from '@/lib/records'
import type { VerdictView } from '../model'

export function DuplicateWarning({ invoiceUrl, paymentTxHash, reason }: NonNullable<VerdictView['duplicateWarning']>) {
  const invoiceId = invoiceUrl && /^\/api\/invoices\/([^/?#:]+)$/.exec(invoiceUrl)?.[1]
  const mode = useAppMode()
  const network = mode.status === 'ready' ? mode.meta.network : undefined

  return (
    <p className="flex items-start gap-2 text-sm wrap-anywhere">
      <TriangleAlert aria-hidden className="mt-0.5 size-4 shrink-0 text-warning" />
      <span>
        {reason}{' '}
        {invoiceId ? (
          <a
            href={`/app/invoices/${encodeURIComponent(invoiceId)}`}
            className="rounded-sm font-medium text-info underline underline-offset-4 focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2"
          >
            Earlier invoice
          </a>
        ) : paymentTxHash ? (
          <span role="group" aria-label="Earlier payment">
            <span aria-hidden>Earlier payment </span>
            <TransactionLink hash={paymentTxHash} url={stellarTransactionUrl(paymentTxHash, network)} />
          </span>
        ) : null}
      </span>
    </p>
  )
}
