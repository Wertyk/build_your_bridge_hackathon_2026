import { CircleAlert, CircleCheck, Clock, Upload } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'

import type { useUploadInvoice } from '../hooks/useUploadInvoice'

const focus = 'rounded-md focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2'
const field = `${focus} bg-background`

export function UploadInvoice({ upload }: { upload: ReturnType<typeof useUploadInvoice> }) {
  if (!upload.live) return null

  return (
    <div className="flex flex-wrap items-center gap-3">
      <Button type="button" variant="outline" className={`${focus} border-input`} onClick={upload.begin}>
        <Upload aria-hidden />
        Upload invoice
      </Button>
      {upload.uploaded && (
        <p role="status" className="flex items-center gap-2 text-sm text-success">
          <CircleCheck aria-hidden className="size-4 shrink-0" />
          Invoice uploaded.
        </p>
      )}
      <Dialog
        open={upload.open}
        onOpenChange={upload.setOpen}
        disablePointerDismissal={upload.pending}
      >
        <DialogContent
          showCloseButton={false}
          className="max-h-[calc(100dvh-2rem)] overflow-y-auto rounded-md border p-4 shadow-[0_8px_24px_-8px_color-mix(in_srgb,var(--foreground)_25%,transparent)] ring-0 sm:p-6"
        >
          <DialogHeader className="gap-1.5">
            <DialogTitle className="text-lg/6 font-semibold">Upload invoice</DialogTitle>
            <DialogDescription>Choose a PDF, PNG or JPEG with a payment QR code.</DialogDescription>
          </DialogHeader>
          <form onSubmit={upload.submit} className="space-y-4">
            <div className="space-y-2">
              <Label htmlFor="invoice-file" className="text-xs">Invoice file</Label>
              <Input
                ref={upload.fileInput}
                id="invoice-file"
                type="file"
                accept=".pdf,.png,.jpg,.jpeg,application/pdf,image/png,image/jpeg"
                onChange={(event) => upload.setFile(event.currentTarget.files?.[0] ?? null)}
                disabled={upload.pending}
                hidden
              />
              <div className="flex min-w-0 items-center gap-2">
                <Button type="button" variant="outline" className="shrink-0 border-input" disabled={upload.pending} onClick={upload.chooseFile}>Choose file</Button>
                {upload.fileSummary && <p className="truncate text-xs text-muted-foreground" title={upload.fileSummary}>{upload.fileSummary}</p>}
              </div>
            </div>
            <div className="space-y-2">
              <Label htmlFor="invoice-supplier" className="text-xs">
                Supplier name as printed on the invoice
              </Label>
              <Input
                id="invoice-supplier"
                required
                aria-describedby="invoice-supplier-help"
                value={upload.draft.supplierName}
                onChange={(event) => upload.setSupplierName(event.currentTarget.value)}
                disabled={upload.pending}
                className={field}
              />
            </div>
            <p id="invoice-supplier-help" className="text-xs text-muted-foreground">Compared with the name the bank returns</p>
            <div className="space-y-2">
              <Label htmlFor="invoice-number" className="text-xs">
                Invoice number <span className="font-normal text-muted-foreground">(optional)</span>
              </Label>
              <Input
                id="invoice-number"
                value={upload.draft.invoiceNumber}
                onChange={(event) => upload.setInvoiceNumber(event.currentTarget.value)}
                disabled={upload.pending}
                className={field}
              />
            </div>
            {upload.pending && (
              <p role="status" className="flex items-start gap-2 text-muted-foreground">
                <Clock aria-hidden className="size-4 shrink-0" />
                Uploading invoice and verifying its QR…
              </p>
            )}
            {upload.error && (
              <p role="alert" className="flex items-start gap-2 wrap-anywhere text-danger">
                <CircleAlert aria-hidden className="mt-0.5 size-4 shrink-0" />
                {upload.error}
              </p>
            )}
            <div className="flex justify-end gap-2 border-t pt-3">
              <DialogClose
                render={<Button type="button" variant="ghost" className={focus} />}
                disabled={upload.pending}
              >
                Cancel
              </DialogClose>
              <Button type="submit" className={focus} disabled={!upload.canSubmit}>
                Upload invoice
              </Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  )
}
