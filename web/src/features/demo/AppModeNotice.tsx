import { ReplayBanner } from './components/ReplayBanner'
import { useReplayPath } from './hooks/useReplayPath'
import { useAppMode } from './hooks/useAppMode'

export function AppModeNotice() {
  const mode = useAppMode()
  const links = useReplayPath(mode.status === 'ready' && mode.meta.mode === 'replay')
  if (mode.status === 'error') return <ReplayBanner retry={mode.retry} />
  if (mode.status === 'ready' && mode.meta.mode === 'replay') {
    return <ReplayBanner recordedDate={mode.recordedDate} links={links} />
  }
  return null
}
