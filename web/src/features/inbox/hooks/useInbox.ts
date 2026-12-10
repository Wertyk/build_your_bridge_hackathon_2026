import { useEffect, useState } from 'react'

import type { CountersignApi } from '@/data/api'
import type { Invoice } from '@/data/types'
import { useApi } from '@/data/useApi'
import { toBatchInvoice, useApproveBatch, type BatchInvoice } from '@/features/approve/hooks/useApproveBatch'
import type { VopOutcome } from '@/lib/outcomes'

export type InboxRow = BatchInvoice & {
  outcome: VopOutcome
  approvals: string
}

type InboxResult =
  | { status: 'empty' }
  | { status: 'error' }
  | { status: 'ready'; rows: InboxRow[]; defaultId: string }

type RequestResult = { api: CountersignApi; attempt: number; inbox: InboxResult }

function toInboxResult(invoices: Invoice[]): InboxResult {
  if (invoices.length === 0) return { status: 'empty' }

  const firstBlocked = invoices.find((invoice) => invoice.vop.blocked)
  return { status: 'ready', rows: invoices.map(toInboxRow), defaultId: firstBlocked?.id ?? invoices[0].id }
}

function toInboxRow(invoice: Invoice): InboxRow {
  const { vop } = invoice
  return {
    ...toBatchInvoice(invoice),
    outcome: vop.outcome,
    approvals: vop.blocked
      ? 'Blocked'
      : vop.requiredApprovals === 1
        ? '1 approval'
        : `${vop.requiredApprovals} approvals`,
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
    api.listInvoices().then(toInboxResult).then(
      (inbox) => {
        if (current) setResult({ api, attempt, inbox })
      },
      () => {
        if (current) setResult({ api, attempt, inbox: { status: 'error' } })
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

  function selectInvoice(id: string) {
    const url = new URL(window.location.href)
    if (url.searchParams.get('invoice') === id) return
    url.searchParams.set('invoice', id)
    window.history.pushState(window.history.state, '', url)
    setInvoiceParam(id)
  }

  function addInvoice(invoice: Invoice) {
    const row = toInboxRow(invoice)
    setUploadedRows((rows) => [row, ...rows.filter(({ id }) => id !== row.id)])
    selectInvoice(invoice.id)
  }

  const inbox = result?.api === api && result.attempt === attempt ? result.inbox : { status: 'loading' } as const
  if (inbox.status !== 'ready' && uploadedRows.length === 0) return { ...inbox, retry, addInvoice }

  const serverRows = inbox.status === 'ready' ? inbox.rows : []
  const rows = [...uploadedRows, ...serverRows.filter(({ id }) => !uploadedRows.some((row) => row.id === id))]

  const requested = rows.find((row) => row.id === invoiceParam)
  const defaultId = inbox.status === 'ready' ? inbox.defaultId : rows[0].id
  return { status: 'ready', rows, selectedId: requested?.id ?? defaultId, selectInvoice, addInvoice } as const
}

export function useInboxBatch(rows: InboxRow[]) {
  const [checked, setChecked] = useState<Set<string>>(() => new Set())
  const eligible = rows.filter((row) => !row.blocked)
  const selectedIds = eligible.filter(({ id }) => checked.has(id)).map(({ id }) => id)
  const approval = useApproveBatch(rows, selectedIds)

  function setIncluded(id: string, included: boolean) {
    if (!eligible.some((row) => row.id === id)) return

    setChecked((previous) => {
      const next = new Set(previous)
      if (included) next.add(id)
      else next.delete(id)
      return next
    })
  }

  return { selectedIds, setIncluded, approval }
}
