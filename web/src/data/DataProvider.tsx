import type { ReactNode } from 'react'
import { fixturesApi } from './fixtures'
import { httpApi } from './http'
import { ApiContext } from './useApi'

const adapters = { http: httpApi, fixtures: fixturesApi }

export function DataProvider({ children }: { children: ReactNode }) {
  const source: unknown = import.meta.env.VITE_DATA_SOURCE ?? 'http'
  if (source !== 'http' && source !== 'fixtures') {
    throw new Error('VITE_DATA_SOURCE must be set to http or fixtures')
  }

  return <ApiContext.Provider value={adapters[source]}>{children}</ApiContext.Provider>
}
