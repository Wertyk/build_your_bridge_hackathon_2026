import { useEffect, useState } from 'react'

import type { CountersignApi } from '@/data/api'
import type { Invoice, PassportSummary } from '@/data/types'
import { useApi } from '@/data/useApi'
import { toBatchInvoice, useApproveBatch, type BatchInvoice } from '@/features/approve/hooks/useApproveBatch'
import { batchUrl, passportUrl } from '@/lib/records'
import { formatUtcDateTime, formatUtcDayAndMonth } from '@/lib/time'

export type InboxRow = BatchInvoice & {
  fileName?: string
  status: Invoice['status']
  lifecycle: string
  record?: { href: string; label: string }
  paidAt?: { at: string; label: string }
}

type InboxResult =
  | { status: 'empty' }
  | { status: 'error' }
  | { status: 'ready'; rows: InboxRow[]; defaultId: string }

type RequestResult = { api: CountersignApi; inbox: InboxResult }

async function loadInbox(api: CountersignApi): Promise<InboxResult> {
  const invoices = await api.listInvoices()
  const passports = invoices.some(({ status }) => status === 'paid') ? await api.listPassports().catch(() => []) : []
  const byPayout = new Map(passports.map((passport) => [passport.payoutId, passport]))
  if (invoices.length === 0) return { status: 'empty' }

  const firstBlocked = invoices.find((invoice) => invoice.vop.blocked)
  return { status: 'ready', rows: invoices.map((invoice) => toInboxRow(invoice, byPayout.get(invoice.payoutId ?? ''))), defaultId: firstBlocked?.id ?? invoices[0].id }
}

function toInboxRow(invoice: Invoice, passport?: PassportSummary, fileName?: string): InboxRow {
  const { status, vop, payoutId, batchId } = invoice
  const paidAt = passport?.paidAt
  const lifecycle: Record<InboxRow['status'], string> = {
    open: `Needs ${vop.requiredApprovals}`,
    in_batch: 'In batch',
    paying: 'Paying',
    paid: paidAt ? `Paid ${formatUtcDayAndMonth(paidAt)}` : 'Paid',
    blocked: 'Blocked',
    cancelled: 'Cancelled',
    failed: 'Failed',
  }
  return {
    ...toBatchInvoice(invoice, fileName),
    fileName,
    status,
    lifecycle: lifecycle[status],
    record: status === 'paid' && payoutId
      ? { href: passportUrl(payoutId), label: 'Open passport' }
      : batchId ? { href: batchUrl(batchId), label: 'Open batch' } : undefined,
    paidAt: paidAt ? { at: paidAt, label: formatUtcDateTime(paidAt) } : undefined,
  }
}

function readInvoiceParam() {
  return new URLSearchParams(window.location.search).get('invoice')
}

export function useInbox() {
  const api = useApi()
  const [attempt, setAttempt] = useState(0)
  const [result, setResult] = useState<RequestResult | null>(null)
  const [invoiceParam, setInvoiceParam] = useState(readInvoiceParam)
  const [uploadedRows, setUploadedRows] = useState<InboxRow[]>([])

  useEffect(() => {
    let current = true
    loadInbox(api).then(
      (inbox) => {
        if (current) setResult({ api, inbox })
      },
      () => {
        if (current) setResult({ api, inbox: { status: 'error' } })
      },
    )
    return () => {
      current = false
    }
  }, [api, attempt])

  useEffect(() => {
    const syncSelection = () => setInvoiceParam(readInvoiceParam())
    window.addEventListener('popstate', syncSelection)
    return () => window.removeEventListener('popstate', syncSelection)
  }, [])

  const retry = () => setAttempt((value) => value + 1)

  function selectInvoice(id: string, reveal = false) {
    if (reveal && window.matchMedia('(max-width: 1349px)').matches) {
      document.getElementById('invoice-verdict')?.scrollIntoView?.({ block: 'start' })
    }
    const url = new URL(window.location.href)
    if (url.searchParams.get('invoice') === id) return
    url.searchParams.set('invoice', id)
    window.history.pushState(window.history.state, '', url)
    setInvoiceParam(id)
  }

  function addInvoice(invoice: Invoice, fileName?: string) {
    const row = toInboxRow(invoice, undefined, fileName)
    setUploadedRows((rows) => [row, ...rows.filter(({ id }) => id !== row.id)])
    selectInvoice(invoice.id)
  }

  const inbox = result?.api === api ? result.inbox : { status: 'loading' } as const
  if (inbox.status !== 'ready' && uploadedRows.length === 0) return { ...inbox, retry, addInvoice }

  const serverRows = inbox.status === 'ready' ? inbox.rows : []
  const rows = [
    ...uploadedRows.map((row) => {
      const current = serverRows.find(({ id }) => id === row.id)
      return current ? { ...current, accessibleName: current.invoiceNumber === 'No invoice number' ? row.accessibleName : current.accessibleName, fileName: row.fileName } : row
    }),
    ...serverRows.filter(({ id }) => !uploadedRows.some((row) => row.id === id)),
  ]

  const requested = rows.find((row) => row.id === invoiceParam)
  const defaultId = inbox.status === 'ready' ? inbox.defaultId : rows[0].id
  return { status: 'ready', rows, selectedId: requested?.id ?? defaultId, selectInvoice, addInvoice, retry } as const
}

export function useInboxBatch(rows: InboxRow[], refresh: () => void) {
  const [checked, setChecked] = useState<Set<string>>(() => new Set())
  const eligible = rows.filter((row) => row.status === 'open' && !row.blocked)
  const selectedRows = eligible.filter(({ id }) => checked.has(id))
  const selectedIds = selectedRows.map(({ id }) => id)
  const selectionLabel = selectedRows.length === 0 ? 'Select invoices' : [
    `${selectedRows.length} ${selectedRows.length === 1 ? 'invoice' : 'invoices'}`,
    [...new Set(selectedRows.map(({ currency }) => currency))].join(', '),
    `needs ${Math.max(...selectedRows.map(({ requiredApprovals }) => requiredApprovals))}`,
  ].join(' · ')
  const approval = useApproveBatch(rows, selectedIds, undefined, refresh)

  function setIncluded(id: string, included: boolean) {
    if (!eligible.some((row) => row.id === id)) return

    setChecked((previous) => {
      const next = new Set(previous)
      if (included) next.add(id)
      else next.delete(id)
      return next
    })
  }

  return { selectedIds, selectionLabel, setIncluded, approval }
}
