import { expect, it } from 'vitest'

import { createStepTimeFormatter, formatUtcDate, formatUtcDateTime } from '@/lib/time'

const recordedAt = '2026-12-10T18:31:07.528131Z'

it('formats the recording date and approval timestamp in UTC', () => {
  expect(formatUtcDate(Date.parse(recordedAt))).toBe('10 Dec 2026')
  expect(formatUtcDateTime(recordedAt)).toBe('10 Dec 2026, 18:31 UTC')
})

it('formats steps day-first with seconds and the selected short time zone', () => {
  const at = new Date(recordedAt)
  const utc = createStepTimeFormatter('UTC')
  expect(utc.format(at)).toBe('10 Dec, 18:31:07 UTC')
  expect(createStepTimeFormatter('Europe/Moscow').format(at)).toBe('10 Dec, 21:31:07 GMT+3')
  expect(utc.format(new Date('2026-01-03T00:02:03Z'))).toBe('3 Jan, 00:02:03 UTC')
})
