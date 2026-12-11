import { CircleAlert, Inbox } from 'lucide-react'

import { Button } from '@/components/ui/button'

export function InboxEmpty({ message = 'No invoices to review.' }: { message?: string }) {
  return (
    <p role="status" className="flex items-center gap-2 border-y px-3 py-4 text-sm text-muted-foreground">
      <Inbox className="size-4 shrink-0" aria-hidden />
      {message}
    </p>
  )
}

export function InboxError({ onRetry }: { onRetry: () => void }) {
  return (
    <div className="space-y-3 border-y px-3 py-4">
      <p role="alert" className="flex items-center gap-2 text-sm">
        <CircleAlert className="size-4 shrink-0 text-danger" aria-hidden />
        We could not load invoices.
      </p>
      <Button variant="outline" className="border-input" onClick={onRetry}>Try again</Button>
    </div>
  )
}
