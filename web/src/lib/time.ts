const locale = 'en-GB'
const date = { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' } as const
const clock = { hour: '2-digit', minute: '2-digit', hourCycle: 'h23', timeZone: 'UTC' } as const
const utcDate = new Intl.DateTimeFormat(locale, date)
const utcDayAndMonth = new Intl.DateTimeFormat(locale, { day: date.day, month: date.month, timeZone: date.timeZone })
const utcTime = new Intl.DateTimeFormat(locale, clock)
const utcTimeSeconds = new Intl.DateTimeFormat(locale, { ...clock, second: '2-digit' })

export function formatUtcDate(timestamp: number): string {
  return utcDate.format(timestamp)
}

export function formatUtcDayAndMonth(at: string): string {
  return utcDayAndMonth.format(Date.parse(at))
}

export function formatUtcTime(at: string, seconds = false): string {
  return `${(seconds ? utcTimeSeconds : utcTime).format(Date.parse(at))} UTC`
}

export function formatUtcDateTime(at: string, seconds = false): string {
  return `${formatUtcDate(Date.parse(at))}, ${formatUtcTime(at, seconds)}`
}
