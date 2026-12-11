import { expect, it } from 'vitest'

import { formatUtcDate, formatUtcDateTime, formatUtcTime } from '@/lib/time'

const recordedAt = '2026-12-10T18:31:07.528131Z'

it('formats the recording date and approval timestamp in UTC', () => {
  expect(formatUtcDate(Date.parse(recordedAt))).toBe('10 Dec 2026')
  expect(formatUtcDateTime(recordedAt)).toBe('10 Dec 2026, 18:31 UTC')
})

it('formats the same instant in UTC with optional seconds', () => {
  expect(formatUtcDateTime(recordedAt, true)).toBe('10 Dec 2026, 18:31:07 UTC')
  expect(formatUtcDateTime('2026-12-10T21:31:07+03:00', true)).toBe('10 Dec 2026, 18:31:07 UTC')
  expect(formatUtcTime('2026-01-03T00:02:03Z')).toBe('00:02 UTC')
})
