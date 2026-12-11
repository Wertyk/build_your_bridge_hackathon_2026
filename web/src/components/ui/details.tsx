import { cn } from 'cn'
import { ChevronRight } from 'lucide-react'
import type { ReactNode } from 'react'

export function Details({ children, label = 'Details', open, className }: {
  children: ReactNode
  label?: ReactNode
  open?: boolean
  className?: string
}) {
  return (
    <details open={open} className={cn('group/details', className)}>
      <summary className="flex w-fit cursor-pointer list-none items-center gap-1.5 rounded-sm py-1 text-xs font-medium text-muted-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 [&::-webkit-details-marker]:hidden">
        <ChevronRight aria-hidden className="size-4 shrink-0 group-open/details:rotate-90" />
        {label}
      </summary>
      <div className="mt-2">{children}</div>
    </details>
  )
}
