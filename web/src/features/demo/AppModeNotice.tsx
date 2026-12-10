import { ReplayBanner } from './components/ReplayBanner'
import { useAppMode } from './hooks/useAppMode'

export function AppModeNotice() {
  const mode = useAppMode()
  if (mode.status === 'error') return <ReplayBanner retry={mode.retry} />
  if (mode.status === 'ready' && mode.meta.mode === 'replay') {
    return <ReplayBanner recordedDate={mode.recordedDate} />
  }
  return null
}
