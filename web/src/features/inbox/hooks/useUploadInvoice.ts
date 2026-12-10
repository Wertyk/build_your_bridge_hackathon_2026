import { useRef, useState, type FormEvent } from 'react'

import { ApiResponseError } from '@/data/api'
import type { Invoice } from '@/data/types'
import { useApi } from '@/data/useApi'
import { useOperator } from '@/features/operator/hooks/useOperator'

const emptyDraft = { file: null as File | null, supplierName: '', invoiceNumber: '' }

export function useUploadInvoice(onUploaded: (invoice: Invoice) => void) {
  const api = useApi()
  const operator = useOperator()
  const [open, setOpen] = useState(false)
  const [draft, setDraft] = useState(emptyDraft)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [uploaded, setUploaded] = useState(false)
  const inFlight = useRef(false)

  function setOpenFromDialog(next: boolean) {
    if (inFlight.current) return
    if (!next) {
      setError(null)
      setDraft(emptyDraft)
    }
    setOpen(next)
  }

  function begin() {
    operator.run(async () => {
      setUploaded(false)
      setOpen(true)
    })
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const { file, supplierName, invoiceNumber } = draft
    if (!file || inFlight.current) return

    operator.run(async () => {
      if (inFlight.current) return
      inFlight.current = true
      setPending(true)
      setError(null)

      try {
        const invoice = await api.uploadInvoice({
          file,
          supplierName: supplierName.trim() || undefined,
          invoiceNumber: invoiceNumber.trim() || undefined,
        })
        onUploaded(invoice)
        setOpen(false)
        setDraft(emptyDraft)
        setUploaded(true)
      } catch (error) {
        if (error instanceof ApiResponseError && error.status === 401) throw error
        setError(error instanceof ApiResponseError ? error.message : 'Could not upload the invoice. Try again.')
      } finally {
        inFlight.current = false
        setPending(false)
      }
    })
  }

  return {
    live: operator.live,
    open: open && operator.request === null,
    setOpen: setOpenFromDialog,
    begin,
    submit,
    pending,
    error,
    uploaded,
    draft,
    setFile: (file: File | null) => setDraft((current) => ({ ...current, file })),
    setSupplierName: (supplierName: string) => setDraft((current) => ({ ...current, supplierName })),
    setInvoiceNumber: (invoiceNumber: string) => setDraft((current) => ({ ...current, invoiceNumber })),
  }
}
