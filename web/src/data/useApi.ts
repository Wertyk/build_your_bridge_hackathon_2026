import { createContext, useContext } from 'react'
import type { CountersignApi } from './api'

export const ApiContext = createContext<CountersignApi | null>(null)

export function useApi(): CountersignApi {
  const api = useContext(ApiContext)
  if (!api) throw new Error('useApi must be called within DataProvider')
  return api
}
