import { ReplayBanner } from './components/ReplayBanner'
import { useReplayPath } from './hooks/useReplayPath'
import { useAppMode } from './hooks/useAppMode'

export function AppModeNotice() {
  const mode = useAppMode()
  const path = useReplayPath(mode.status === 'ready' && mode.meta.mode === 'replay')
  if (mode.status === 'error') return <ReplayBanner retry={mode.retry} />
  if (mode.status === 'ready' && mode.meta.mode === 'replay') {
    return <ReplayBanner recordedDate={mode.recordedDate} {...path} />
  }
  if (mode.status === 'ready') {
    return <p role="note" className="border-b bg-muted px-4 py-3 text-xs font-medium md:px-6 print:hidden">Live · sandbox providers</p>
  }
  return null
}
