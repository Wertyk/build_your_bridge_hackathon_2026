import { useEffect, useState } from 'react'

import { ApiResponseError, type CountersignApi } from '@/data/api'
import type { Approval, Passport } from '@/data/types'
import { useApi } from '@/data/useApi'
import { formatMoney, formatRate } from '@/lib/money'
import { formatUtcDateTime } from '@/lib/time'

function transaction(hash: string, url?: string | null) {
  return { hash, shortHash: `${hash.slice(0, 10)}…${hash.slice(-8)}`, url }
}

const approvalSources: Record<Approval['source'], string> = {
  countersign: 'Approved in Countersign',
  fystack: 'Approved in Fystack',
}

function presentPassport(passport: Passport, csvUrl?: string) {
  const { fx, fiatCurrency } = passport
  return {
    payoutId: passport.payoutId,
    invoiceHash: passport.invoiceHash,
    fiat: formatMoney(passport.fiatAmount, fiatCurrency),
    usdc: formatMoney(passport.usdcAmount, 'USDC', { exact: true }),
    payee: passport.vop,
    approvals: passport.approvals
      .toSorted((first, second) => Date.parse(first.at) - Date.parse(second.at))
      .map(({ approver, at, source }) => ({ approver, at, label: formatUtcDateTime(at), sourceLabel: approvalSources[source] })),
    treasuryToVault: transaction(passport.treasuryToVaultTx, passport.treasuryToVaultUrl),
    vaultToGaian: transaction(passport.vaultToGaianTx, passport.vaultToGaianUrl),
    memo: passport.memo,
    orderId: passport.orderId,
    fx: {
      absence: fx.source === 'none' ? `No Reflector price for ${fiatCurrency}` : null,
      reflector: fx.rate === null ? null : formatRate(fx.rate, fiatCurrency),
      gaian: fx.gaianRate === null ? null : formatRate(fx.gaianRate, fiatCurrency),
      spread: fx.spreadBps === null ? null : `${fx.spreadBps} bps`,
      at: fx.at,
      observed: fx.at && formatUtcDateTime(fx.at),
    },
    statusSources: passport.statusSources,
    referenceLine: passport.referenceLine,
    details: JSON.stringify(passport, null, 2),
    csv: csvUrl && { url: csvUrl, filename: `passport-${passport.payoutId}.csv` },
  }
}

export type PassportView = ReturnType<typeof presentPassport>

type PassportResult = { status: 'empty' } | { status: 'error' } | { status: 'ready'; view: PassportView }

export function usePassport(payoutId: string) {
  const api = useApi()
  const [attempt, setAttempt] = useState(0)
  const [request, setRequest] = useState<{ api: CountersignApi; payoutId: string; attempt: number; result: PassportResult }>()
  const [copy, setCopy] = useState<{ reference: string; message: string }>()

  useEffect(() => {
    let active = true
    const settle = (result: PassportResult) => {
      if (active) setRequest({ api, payoutId, attempt, result })
    }
    api.getPassport(payoutId)
      .then((passport) => presentPassport(passport, api.passportCsvUrl(payoutId)))
      .then(
        (view) => settle({ status: 'ready', view }),
        (error: unknown) => settle({ status: error instanceof ApiResponseError && error.status === 404 ? 'empty' : 'error' }),
      )
    return () => { active = false }
  }, [api, payoutId, attempt])

  if (request?.api !== api || request.payoutId !== payoutId || request.attempt !== attempt) return { status: 'loading' } as const
  const { result } = request
  if (result.status === 'error') return { status: 'error', retry: () => setAttempt((previous) => previous + 1) } as const
  if (result.status !== 'ready') return result

  const reference = result.view.referenceLine
  return {
    ...result,
    copyMessage: copy?.reference === reference ? copy.message : undefined,
    async copyReference() {
      try {
        await navigator.clipboard.writeText(reference)
        setCopy({ reference, message: 'Reference copied.' })
      } catch {
        setCopy({ reference, message: 'Could not copy the reference. You can select and copy it manually.' })
      }
    },
    print: () => window.print(),
  }
}
