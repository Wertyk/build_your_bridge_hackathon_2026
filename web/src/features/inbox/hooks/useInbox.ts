import { useEffect, useState } from 'react'

import type { CountersignApi } from '@/data/api'
import type { Invoice } from '@/data/types'
import { useApi } from '@/data/useApi'
import { useApproveBatch } from '@/features/approve/hooks/useApproveBatch'
import { formatMoney } from '@/lib/money'
import type { VopOutcome } from '@/lib/outcomes'

export type InboxRow = {
  id: string
  invoiceNumber: string
  supplier: string
  amount: string
  outcome: VopOutcome
  approvals: string
  blocked: boolean
}

type InboxResult =
  | { status: 'empty' }
  | { status: 'error' }
  | { status: 'ready'; rows: InboxRow[]; defaultId: string }

type RequestResult = { api: CountersignApi; attempt: number; inbox: InboxResult }

function toInboxResult(invoices: Invoice[]): InboxResult {
  if (invoices.length === 0) return { status: 'empty' }

  const rows = invoices.map(({ id, invoiceNumber, supplierName, amount, currency, vop }) => ({
    id,
    invoiceNumber,
    supplier: supplierName,
    amount: formatMoney(amount, currency),
    outcome: vop.outcome,
    blocked: vop.blocked,
    approvals: vop.blocked
      ? 'Blocked'
      : vop.requiredApprovals === 1
        ? '1 approval'
        : `${vop.requiredApprovals} approvals`,
  }))
  const firstBlocked = invoices.find((invoice) => invoice.vop.blocked)
  return { status: 'ready', rows, defaultId: firstBlocked?.id ?? invoices[0].id }
}

function readInvoiceParam() {
  return new URLSearchParams(window.location.search).get('invoice')
}

export function useInbox() {
  const api = useApi()
  const [attempt, setAttempt] = useState(0)
  const [result, setResult] = useState<RequestResult | null>(null)
  const [invoiceParam, setInvoiceParam] = useState(readInvoiceParam)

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

  if (result?.api !== api || result.attempt !== attempt) return { status: 'loading' } as const
  const { inbox } = result
  if (inbox.status === 'empty') return inbox
  if (inbox.status === 'error') return { ...inbox, retry }

  const requested = inbox.rows.find((row) => row.id === invoiceParam)
  return { status: 'ready', rows: inbox.rows, selectedId: requested?.id ?? inbox.defaultId, selectInvoice } as const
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
