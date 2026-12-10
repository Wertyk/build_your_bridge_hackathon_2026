import { useEffect, useState } from 'react'

const QUOTE_TTL_SECONDS = 120
const SECOND_MS = 1_000

export function useQuoteCountdown(expiresAt: string | undefined, now: () => number = Date.now) {
  const deadline = expiresAt ? Date.parse(expiresAt) : NaN
  const [, setTick] = useState(0)

  useEffect(() => {
    if (!Number.isFinite(deadline)) return

    let timer: ReturnType<typeof setTimeout> | undefined
    function tick() {
      setTick((previous) => previous + 1)
      const remainingMs = deadline - now()
      if (remainingMs <= 0) return

      // Synchronize ticks to the deadline so the last update lands at expiry.
      timer = setTimeout(tick, remainingMs % SECOND_MS || SECOND_MS)
    }

    tick()
    return () => clearTimeout(timer)
  }, [deadline, now])

  if (!Number.isFinite(deadline)) return null

  const seconds = Math.max(0, Math.ceil((deadline - now()) / SECOND_MS))
  const minutes = Math.floor(seconds / 60)
  return {
    expired: seconds === 0,
    label: `${minutes}:${String(seconds % 60).padStart(2, '0')}`,
    value: Math.min(seconds, QUOTE_TTL_SECONDS),
    max: QUOTE_TTL_SECONDS,
  }
}
