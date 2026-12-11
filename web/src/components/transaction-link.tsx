import { ExternalLink } from 'lucide-react'

import { shortHash } from '@/lib/records'

export function TransactionLink({ hash, url }: { hash: string; url?: string | null }) {
  const code = 'font-mono text-xs wrap-anywhere'
  return url ? (
    <a
      aria-label={hash}
      title={hash}
      href={url}
      target="_blank"
      rel="noopener noreferrer"
      className={`${code} inline-flex items-center gap-1.5 rounded-sm text-info underline decoration-info/40 underline-offset-4 hover:decoration-info focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 print:text-foreground print:no-underline`}
    >
      {shortHash(hash)}
      <ExternalLink aria-hidden className="size-3 shrink-0 print:hidden" />
    </a>
  ) : <code className={code} title={hash}>{shortHash(hash)}</code>
}
