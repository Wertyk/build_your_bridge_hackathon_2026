import { useCallback, useEffect, useState } from 'react'
import { useAppMode } from '@/features/demo/hooks/useAppMode'
import { useApi } from '@/data/useApi'
import { toVerdictView, type VerdictView } from '../model'

export type VerdictState =
  | { status: 'loading' }
  | { status: 'error'; message: string }
  | { status: 'ready'; verdict: VerdictView }

const LOADING: VerdictState = { status: 'loading' }

/** Read one invoice through the data port and turn it into what the verdict panel draws. */
export function useInvoiceVerdict(invoiceId: string, fileName?: string): VerdictState & { retry: () => void; sandbox: boolean } {
  const api = useApi()
  const mode = useAppMode()
  const sandbox = mode.status === 'ready' && (mode.meta.mode === 'replay' || mode.meta.network === 'testnet')
  const [attempt, setAttempt] = useState(0)
  const request = `${invoiceId}#${attempt}`
  const [result, setResult] = useState<{ request: string; state: VerdictState } | null>(null)

  useEffect(() => {
    let current = true
    api.getInvoice(invoiceId).then(
      (invoice) => {
        if (current) setResult({ request, state: { status: 'ready', verdict: toVerdictView(invoice, fileName) } })
      },
      () => {
        if (current) {
          setResult({
            request,
            state: { status: 'error', message: 'The verification result for this invoice could not be loaded.' },
          })
        }
      },
    )
    return () => {
      current = false
    }
  }, [api, invoiceId, fileName, request])

  const retry = useCallback(() => setAttempt((value) => value + 1), [])
  // A result from an earlier request (another invoice, or before a retry) reads as loading.
  const state = result?.request === request ? result.state : LOADING
  return { ...state, retry, sandbox }
}
