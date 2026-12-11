import { useCallback, useEffect, useState } from 'react'
import { ApiResponseError } from '@/data/api'
import type { Invoice } from '@/data/types'
import { useApi } from '@/data/useApi'
import { useAppMode } from '@/features/demo/hooks/useAppMode'
import { toVerdictView, type VerdictView } from '../model'

export type VerdictState =
  | { status: 'loading' }
  | { status: 'not-found' }
  | { status: 'error'; message: string }
  | { status: 'ready'; verdict: VerdictView }

const LOADING: VerdictState = { status: 'loading' }

/** Read one invoice through the data port and turn it into what the verdict panel draws. */
export function useInvoiceVerdict(invoiceId: string, fileName?: string, currentStatus?: Invoice['status']) {
  const api = useApi()
  const mode = useAppMode()
  const sandbox = mode.status === 'ready' && (mode.meta.mode === 'replay' || mode.meta.network === 'testnet')
  const [attempt, setAttempt] = useState(0)
  const [copy, setCopy] = useState<{ evidence: string; message: string }>()
  const request = `${invoiceId}#${attempt}#${currentStatus ?? ''}`
  const [result, setResult] = useState<{ request: string; state: VerdictState } | null>(null)

  useEffect(() => {
    let current = true
    api.getInvoice(invoiceId).then(
      async (invoice) => {
        const passports = invoice.status === 'paid' ? await api.listPassports().catch(() => []) : []
        const paidAt = passports.find(({ payoutId }) => payoutId === invoice.payoutId)?.paidAt
        if (current) setResult({ request, state: { status: 'ready', verdict: toVerdictView(invoice, fileName, paidAt) } })
      },
      (error: unknown) => {
        if (!current) return
        const state: VerdictState = error instanceof ApiResponseError && error.status === 404
          ? { status: 'not-found' }
          : { status: 'error', message: 'The verification result for this invoice could not be loaded.' }
        setResult({ request, state })
      },
    )
    return () => {
      current = false
    }
  }, [api, invoiceId, fileName, request])

  const retry = useCallback(() => setAttempt((value) => value + 1), [])
  // A result from an earlier request (another invoice, or before a retry) reads as loading.
  const state = result?.request === request ? result.state : LOADING
  const evidence = state.status === 'ready' ? state.verdict.evidence : null
  return {
    ...state, retry, sandbox,
    copyMessage: copy?.evidence === evidence ? copy.message : undefined,
    async copyEvidence() {
      if (!evidence) return
      try {
        await navigator.clipboard.writeText(evidence)
        setCopy({ evidence, message: 'Evidence copied.' })
      } catch {
        setCopy({ evidence, message: 'Could not copy the evidence. Try again.' })
      }
    },
  }
}
