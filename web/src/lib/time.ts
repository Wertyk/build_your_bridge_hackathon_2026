const locale = 'en-GB'
const dayAndMonth = { day: 'numeric', month: 'short' } as const
const hoursAndMinutes = { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' } as const

const utcDate = new Intl.DateTimeFormat(locale, { ...dayAndMonth, year: 'numeric', timeZone: 'UTC' })
const utcDateTime = new Intl.DateTimeFormat(locale, {
  ...dayAndMonth,
  year: 'numeric',
  ...hoursAndMinutes,
  timeZone: 'UTC',
  timeZoneName: 'short',
})

export function formatUtcDate(timestamp: number): string {
  return utcDate.format(timestamp)
}

export function formatUtcDateTime(at: string): string {
  return utcDateTime.format(new Date(at))
}

export function createStepTimeFormatter(timeZone?: string): Intl.DateTimeFormat {
  return new Intl.DateTimeFormat(locale, {
    ...dayAndMonth,
    ...hoursAndMinutes,
    second: '2-digit',
    timeZoneName: 'short',
    timeZone,
  })
}
