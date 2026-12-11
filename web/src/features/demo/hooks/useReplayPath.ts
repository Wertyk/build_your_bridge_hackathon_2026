import { useEffect, useState } from 'react'

import type { CountersignApi } from '@/data/api'
import { useApi } from '@/data/useApi'
import { batchUrl, passportUrl } from '@/lib/records'

export type DemoLink = { label: string; href: string }

export function useReplayPath(replay: boolean) {
  const api = useApi()
  const [result, setResult] = useState<{ api: CountersignApi; links: DemoLink[] }>()

  useEffect(() => {
    if (!replay) return
    let active = true
    Promise.allSettled([api.listInvoices(), api.listBatches(), api.listPassports()]).then(([invoices, batches, passports]) => {
      if (!active) return
      const blocked = invoices.status === 'fulfilled' && invoices.value.find(({ status }) => status === 'blocked')
      const passport = passports.status === 'fulfilled' && passports.value[0]
      const batch = batches.status === 'fulfilled' && (batches.value.find(({ payoutId }) => payoutId && passport && payoutId === passport.payoutId)
        ?? batches.value.find(({ status }) => status === 'paid') ?? batches.value[0])
      const payoutId = passport ? passport.payoutId : batch ? batch.payoutId : null
      const links: DemoLink[] = [{ label: 'Inbox', href: '/app/' }]
      if (blocked) links.push({ label: 'Blocked invoice', href: `/app/invoices/${encodeURIComponent(blocked.id)}` })
      links.push({ label: 'Batch', href: batch ? batchUrl(batch.id) : '/app/batches' })
      if (payoutId) links.push({ label: 'Payout', href: `/app/payouts/${encodeURIComponent(payoutId)}` })
      links.push({ label: 'Passport', href: passport ? passportUrl(passport.payoutId) : '/app/passports' })
      setResult({ api, links })
    })
    return () => { active = false }
  }, [api, replay])

  return result?.api === api ? result.links : []
}
