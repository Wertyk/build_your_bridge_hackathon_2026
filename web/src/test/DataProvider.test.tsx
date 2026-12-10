import { renderHook } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { DataProvider } from '@/data/DataProvider'
import { fixturesApi } from '@/data/fixtures'
import { httpApi } from '@/data/http'
import { useApi } from '@/data/useApi'

afterEach(() => vi.unstubAllEnvs())

describe('DataProvider', () => {
  it.each([
    ['fixtures', fixturesApi],
    ['http', httpApi],
    [undefined, httpApi],
  ] as const)('provides the adapter for VITE_DATA_SOURCE=%s', (source, adapter) => {
    vi.stubEnv('VITE_DATA_SOURCE', source)
    const { result } = renderHook(useApi, { wrapper: DataProvider })
    expect(result.current).toBe(adapter)
  })

  it('rejects unknown data sources', () => {
    vi.stubEnv('VITE_DATA_SOURCE', 'fixture')
    expect(() => renderHook(useApi, { wrapper: DataProvider })).toThrow('VITE_DATA_SOURCE')
  })
})
