import { cn } from 'cn'
import type { ComponentProps } from 'react'

import { AlertDialogContent } from './alert-dialog'
import { DialogContent } from './dialog'

const panel = 'max-h-[calc(100dvh-2rem)] overflow-y-auto rounded-md border p-4 shadow-[0_8px_24px_-8px_color-mix(in_srgb,var(--foreground)_25%,transparent)] ring-0 motion-reduce:animate-none sm:p-6'

export function ReviewDialogContent({ className, ...props }: ComponentProps<typeof DialogContent>) {
  return <DialogContent showCloseButton={false} className={cn(panel, className)} {...props} />
}

export function ReviewAlertDialogContent({ className, ...props }: ComponentProps<typeof AlertDialogContent>) {
  return <AlertDialogContent className={cn(panel, 'max-w-[calc(100%-2rem)]', className)} {...props} />
}
