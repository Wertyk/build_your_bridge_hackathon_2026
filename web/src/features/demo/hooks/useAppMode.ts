import { createContext, useContext, useEffect, useState } from 'react'

import type { CountersignApi } from '@/data/api'
import type { ApiMeta } from '@/data/types'
import { useApi } from '@/data/useApi'
import { formatUtcDate } from '@/lib/time'

type ModeResult = { status: 'ready'; meta: ApiMeta } | { status: 'error' }
type AppMode = { status: 'loading' } | { status: 'ready'; meta: ApiMeta; recordedDate: string | null }
  | { status: 'error'; retry: () => void }

export const AppModeContext = createContext<AppMode>({ status: 'loading' })

export function useAppMode() {
  return useContext(AppModeContext)
}

export function useAppModeRequest(): AppMode {
  const api = useApi()
  const [attempt, setAttempt] = useState(0)
  const [request, setRequest] = useState<{ api: CountersignApi; attempt: number; result: ModeResult }>()

  useEffect(() => {
    let active = true
    const settle = (result: ModeResult) => {
      if (active) setRequest({ api, attempt, result })
    }
    api.getMeta().then(
      (meta) => settle({ status: 'ready', meta }),
      () => settle({ status: 'error' }),
    )
    return () => { active = false }
  }, [api, attempt])

  if (request?.api !== api || request.attempt !== attempt) return { status: 'loading' }
  if (request.result.status === 'error') {
    return { status: 'error', retry: () => setAttempt((previous) => previous + 1) }
  }
  const { meta } = request.result
  const recordedAt = meta.recordedAt ? Date.parse(meta.recordedAt) : NaN
  return { status: 'ready', meta, recordedDate: Number.isFinite(recordedAt) ? formatUtcDate(recordedAt) : null }
}
