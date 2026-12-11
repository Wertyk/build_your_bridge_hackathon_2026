import { useEffect, useState } from 'react'

import type { CountersignApi } from '@/data/api'
import type { Invoice, PassportSummary } from '@/data/types'
import { useApi } from '@/data/useApi'
import { toBatchInvoice, useApproveBatch, type BatchInvoice } from '@/features/approve/hooks/useApproveBatch'
import { invoiceLifecycle } from '@/lib/invoice'
import { batchTotal } from '@/features/approve/batch-rows'
import { formatUtcDateTime } from '@/lib/time'

export type InboxRow = BatchInvoice & {
  fileName?: string
  status: Invoice['status']
  lifecycle: string
  record?: { href: string; label: string }
  paidAt?: { at: string; label: string }
}

export const inboxFilters = {
  review: 'To review', payout: 'In payout', paid: 'Paid', blocked: 'Blocked',
} as const
export type InboxFilter = keyof typeof inboxFilters
const emptyFilter: Record<InboxFilter, string> = {
  review: 'No invoices to review.', payout: 'No invoices in payout.',
  paid: 'No paid invoices.', blocked: 'No blocked invoices.',
}

function rowFilter(status: Invoice['status']): InboxFilter {
  if (status === 'open' || status === 'in_batch') return 'review'
  if (status === 'paid' || status === 'blocked') return status
  return 'payout'
}

type InboxResult =
  | { status: 'empty' }
  | { status: 'error' }
  | { status: 'ready'; rows: InboxRow[] }

type RequestResult = { api: CountersignApi; inbox: InboxResult }

async function loadInbox(api: CountersignApi): Promise<InboxResult> {
  const invoices = await api.listInvoices()
  const passports = invoices.some(({ status }) => status === 'paid') ? await api.listPassports().catch(() => []) : []
  const byPayout = new Map(passports.map((passport) => [passport.payoutId, passport]))
  if (invoices.length === 0) return { status: 'empty' }

  return { status: 'ready', rows: invoices.map((invoice) => toInboxRow(invoice, byPayout.get(invoice.payoutId ?? ''))) }
}

function toInboxRow(invoice: Invoice, passport?: PassportSummary, fileName?: string): InboxRow {
  const paidAt = passport?.paidAt
  const lifecycle = invoiceLifecycle(invoice, paidAt)
  return {
    ...toBatchInvoice(invoice, fileName),
    fileName,
    status: invoice.status,
    lifecycle: lifecycle.caption,
    record: lifecycle.record,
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
  const [filterOverride, setFilterOverride] = useState<InboxFilter>()
  function selectFilter(value: readonly string[]) {
    const filter = value[0]
    if (filter && Object.hasOwn(inboxFilters, filter)) setFilterOverride(filter as InboxFilter)
  }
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
    const syncSelection = () => {
      setInvoiceParam(readInvoiceParam())
      setFilterOverride(undefined)
    }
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
    setFilterOverride(rowFilter(invoice.status))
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
  const groups: Record<InboxFilter, InboxRow[]> = { review: [], payout: [], paid: [], blocked: [] }
  for (const row of rows) groups[rowFilter(row.status)].push(row)
  const firstNonEmpty = (Object.keys(inboxFilters) as InboxFilter[]).find((id) => groups[id].length > 0) ?? 'review'
  const filter = filterOverride ?? (requested ? rowFilter(requested.status) : firstNonEmpty)
  const visibleRows = groups[filter]
  const selectedId = visibleRows.find((row) => row.id === invoiceParam)?.id ?? visibleRows[0]?.id
  const filters = (Object.keys(inboxFilters) as InboxFilter[]).map((id) => ({
    id, label: inboxFilters[id], count: groups[id].length,
  }))
  return { status: 'ready', rows: visibleRows, selectedId, filter, filters, emptyMessage: emptyFilter[filter], selectFilter, selectInvoice, addInvoice, retry } as const
}

export function useInboxBatch(rows: InboxRow[], refresh: () => void) {
  const [checked, setChecked] = useState<Set<string>>(() => new Set())
  const eligible = rows.filter((row) => row.status === 'open' && !row.blocked)
  const selectedRows = eligible.filter(({ id }) => checked.has(id))
  const selectedIds = selectedRows.map(({ id }) => id)
  const approvalsNeeded = Math.max(0, ...selectedRows.map(({ requiredApprovals }) => requiredApprovals))
  const selectionLabel = selectedRows.length === 0 ? 'Select invoices' : [
    `${selectedRows.length} ${selectedRows.length === 1 ? 'invoice' : 'invoices'}`,
    batchTotal(selectedRows),
    `${approvalsNeeded} approval${approvalsNeeded === 1 ? '' : 's'} needed`,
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
