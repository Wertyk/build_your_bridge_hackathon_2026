import { useEffect, useState } from 'react'

import { ApiResponseError, type CountersignApi } from '@/data/api'
import type { Passport } from '@/data/types'
import { useApi } from '@/data/useApi'
import { useAppMode } from '@/features/demo/hooks/useAppMode'
import { approvalLabel } from '@/lib/approvals'
import { invoiceIdentity } from '@/lib/invoice'
import { formatMoney, formatRate } from '@/lib/money'
import { formatUtcDateTime } from '@/lib/time'

function presentPassport(passport: Passport, csvUrl?: string) {
  const { fx, fiatCurrency } = passport
  return {
    payoutId: passport.payoutId,
    ...invoiceIdentity(passport.invoiceNumber, passport.supplierName, passport.payoutId),
    sharedId: passport.payoutId === passport.invoiceHash,
    remainder: passport.remainderUsdc && {
      amount: formatMoney(passport.remainderUsdc, 'USDC', { exact: true }),
      hash: passport.remainderTx,
      url: passport.remainderUrl,
    },
    holder: passport.holderName || passport.vop.bankName,
    paidTime: passport.paidAt && formatUtcDateTime(passport.paidAt),
    invoiceHash: passport.invoiceHash,
    fiat: formatMoney(passport.fiatAmount, fiatCurrency),
    usdc: formatMoney(passport.usdcAmount, 'USDC'),
    payee: passport.vop,
    approvals: passport.approvals
      .toSorted((first, second) => Date.parse(first.at) - Date.parse(second.at))
      .map((approval) => ({ approver: approval.approver, at: approval.at, label: formatUtcDateTime(approval.at), sourceLabel: approvalLabel(approval) })),
    treasuryToVault: { hash: passport.treasuryToVaultTx, url: passport.treasuryToVaultUrl },
    vaultToGaian: { hash: passport.vaultToGaianTx, url: passport.vaultToGaianUrl },
    memo: passport.memo,
    orderId: passport.orderId,
    fx: {
      absence: fx.source === 'none'
        ? fiatCurrency === 'VND'
          ? 'No independent oracle rate for VND. Reflector covers PHP, BRL, ARS, PEN, COP.'
          : `Reflector rate unavailable for ${fiatCurrency}.`
        : null,
      reflector: fx.rate === null ? null : formatRate(fx.rate, fiatCurrency),
      gaian: fx.gaianRate === null ? null : formatRate(fx.gaianRate, fiatCurrency),
      effective: formatRate(fx.effectiveRate, fiatCurrency),
      effectiveLabel: `Effective rate (${fiatCurrency} per USDC paid, fees included)`,
      spreadLabel: fx.gaianRate === null ? 'Effective rate vs. Reflector' : 'Spread',
      spread: fx.spreadBps === null ? null : `${fx.spreadBps} bps`,
      at: fx.at,
      observed: fx.at && formatUtcDateTime(fx.at),
    },
    statusSources: passport.statusSources,
    referenceParts: passport.referenceLine.split(' · '),
    referenceLine: passport.referenceLine,
    details: JSON.stringify(passport, null, 2),
    csv: csvUrl && { url: csvUrl, filename: `passport-${passport.payoutId}.csv` },
  }
}

export type PassportView = ReturnType<typeof presentPassport> & { timeSource?: 'live' | 'replay' }

type PassportResult = { status: 'empty' } | { status: 'error' } | { status: 'ready'; view: PassportView }

export function usePassport(payoutId: string) {
  const api = useApi()
  const mode = useAppMode()
  const [attempt, setAttempt] = useState(0)
  const [request, setRequest] = useState<{ api: CountersignApi; payoutId: string; attempt: number; result: PassportResult }>()
  const [copy, setCopy] = useState<{ payoutId: string; message: string }>()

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

  async function copyText(value: string, label: string) {
    try {
      await navigator.clipboard.writeText(value)
      setCopy({ payoutId, message: `${label} copied.` })
    } catch {
      setCopy({ payoutId, message: `Could not copy the ${label.toLowerCase()}. You can select and copy it manually.` })
    }
  }

  return {
    ...result,
    view: { ...result.view, timeSource: mode.status === 'ready' ? mode.meta.mode : undefined },
    copyMessage: copy?.payoutId === payoutId ? copy.message : undefined,
    copyReference: () => copyText(result.view.referenceLine, 'Reference'),
    copyIdentifier: () => copyText(result.view.payoutId, 'Identifier'),
    print: () => window.print(),
  }
}
