import { useRef, useState } from 'react'

import { ApiResponseError, getPayoutKey } from '@/data/api'
import { useApi } from '@/data/useApi'
import { useOperator } from '@/features/operator/hooks/useOperator'

type StartState =
  | { status: 'idle'; batchId?: undefined }
  | { status: 'starting' | 'started'; batchId: string }
  | { status: 'error'; batchId: string; message: string }

export function useStartPayout(batchId: string | undefined) {
  const api = useApi()
  const operator = useOperator()
  const [stored, setState] = useState<StartState>({ status: 'idle' })
  const state: StartState = stored.batchId === batchId ? stored : { status: 'idle' }
  const inFlight = useRef(false)

  function start() {
    if (!batchId || inFlight.current || state.status === 'started') return
    operator.run(async () => {
      if (inFlight.current) return
      inFlight.current = true
      setState({ status: 'starting', batchId })

      try {
        const { id } = await api.startPayout(batchId, getPayoutKey(batchId))
        setState({ status: 'started', batchId })
        window.history.pushState(null, '', `/app/payouts/${encodeURIComponent(id)}`)
        window.dispatchEvent(new PopStateEvent('popstate'))
      } catch (error) {
        if (error instanceof ApiResponseError && error.status === 401) {
          setState({ status: 'idle' })
          throw error
        }
        setState({
          status: 'error',
          batchId,
          message: error instanceof ApiResponseError ? error.message : 'Could not start the payout. Try again.',
        })
      } finally {
        inFlight.current = false
      }
    })
  }

  return { state, start, pending: state.status === 'starting' }
}
