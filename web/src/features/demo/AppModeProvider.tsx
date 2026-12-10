import type { ReactNode } from 'react'

import { AppModeContext, useAppModeRequest } from './hooks/useAppMode'

export function AppModeProvider({ children }: { children: ReactNode }) {
  const mode = useAppModeRequest()
  return <AppModeContext.Provider value={mode}>{children}</AppModeContext.Provider>
}
