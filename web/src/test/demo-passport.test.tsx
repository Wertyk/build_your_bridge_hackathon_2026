import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'

import App from '@/App'
import type { CountersignApi } from '@/data/api'
import { fixturesApi } from '@/data/fixtures'
import { httpApi } from '@/data/http'
import { ApiContext } from '@/data/useApi'
import recordedPassport from '../../../tests/fixtures/api/passport.json'

const passportPath = `/app/passports/${recordedPassport.payoutId}`
const timelinePath = `/app/payouts/${recordedPassport.payoutId}`
const replayNotice = /Replay of a recorded Stellar testnet run · 10 Dec 2026 · read-only/

function renderAt(path: string, api: CountersignApi = fixturesApi) {
  window.history.replaceState(null, '', path)
  return render(<ApiContext.Provider value={api}><App /></ApiContext.Provider>)
}

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

it('lets a judge review the five recorded steps without sending a monetary request', async () => {
  const createBatch = vi.fn(fixturesApi.createBatch)
  const approveBatch = vi.fn(fixturesApi.approveBatch)
  const startPayout = vi.fn(fixturesApi.startPayout)
  const api = { ...fixturesApi, createBatch, approveBatch, startPayout }
  const inbox = renderAt('/app/', api)
  expect(await screen.findByText(replayNotice)).toBeVisible()
  expect(screen.getByText('Live payouts need an operator.', { exact: false })).toBeVisible()
  expect(screen.getByRole('link', { name: 'Skip to content' })).toHaveAttribute('href', '#main-content')
  expect(await screen.findByRole('link', { name: '2. Blocked invoice' })).toHaveAttribute('href', '/app/invoices/details_changed')
  await userEvent.click(await screen.findByRole('button', { name: 'Blocked 1' }))
  expect(await screen.findByRole('heading', { name: 'Blocked' })).toBeVisible()
  expect(screen.queryByRole('button', { name: 'Approve batch' })).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Operator sign-in' })).not.toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'Batches' })).toHaveAttribute('href', '/app/batches')
  inbox.unmount()

  const batches = renderAt('/app/batches', api)
  const table = within(await screen.findByRole('table', { name: 'Batches' }))
  expect(table.getByText('INV-2026-0412')).toBeVisible()
  expect(table.getByText('Tran Minh Quang')).toBeVisible()
  expect(table.getAllByText('Paid')[0].querySelector('svg')).toHaveAttribute('aria-hidden', 'true')
  expect(table.getByText(recordedPassport.approvals[0].approver)).toBeVisible()
  expect(table.getByText('18:31 UTC')).toBeVisible()
  expect(table.getByText('100.00 USDC')).toBeVisible()
  expect(table.getByText('95.84 USDC')).toBeVisible()
  expect(table.getByRole('link', { name: 'Open payout for INV-2026-0412' })).toHaveAttribute('href', timelinePath)
  expect(table.getByRole('link', { name: 'Open passport for INV-2026-0412' })).toHaveAttribute('href', passportPath)
  await userEvent.click(table.getByRole('button', { name: 'Review approvals' }))
  const recordedDialog = await screen.findByRole('dialog', { name: 'Recorded batch approval' })
  const dialog = within(recordedDialog)
  await waitFor(() => expect(recordedDialog).toHaveFocus())
  expect(dialog.getByText(recordedPassport.approvals[0].approver)).toBeVisible()
  expect(dialog.getByText('10 Dec 2026, 18:31 UTC')).toHaveAttribute('datetime', recordedPassport.approvals[0].at)
  expect(dialog.getByText('1 of 1')).toBeVisible()
  expect(dialog.getByText('Quote at approval, valid until 18:34 UTC. Each payout took a fresh quote after its vault was funded.')).toBeVisible()
  expect(dialog.queryByText(/Quote used for this payout/)).not.toBeInTheDocument()
  expect(dialog.queryByRole('button', { name: /^Approve$/ })).not.toBeInTheDocument()
  expect(dialog.queryByRole('button', { name: 'Start payout' })).not.toBeInTheDocument()
  expect(dialog.getByText('Read-only replay — approvals need an operator in live mode.')).toBeVisible()
  batches.unmount()

  const timeline = renderAt(timelinePath, api)
  expect(await screen.findByRole('note', { name: 'Replay mode' })).toBeVisible()
  expect(await screen.findByText("Gaian reports 2,450,000 VND paid to the account held by TRAN MINH QUANG. Status time in the recording: 10 Dec 2026, 18:32 UTC.")).toBeVisible()
  expect(await screen.findByText('INV-2026-0412 · Tran Minh Quang · 2,450,000 VND · paid 95.84 USDC · ceiling 100.00 USDC')).toBeVisible()
  expect(document.title).toBe('Payout · INV-2026-0412 · Countersign')
  expect(screen.getByRole('link', { name: 'Open payment passport' })).toHaveAttribute('href', passportPath)
  timeline.unmount()

  renderAt(passportPath, api)
  expect(screen.getByRole('heading', { name: 'Payment passport', level: 1 })).toBeVisible()
  expect(await screen.findByText('INV-2026-0412 · Tran Minh Quang')).toBeVisible()
  expect(screen.getByText("Gaian reports 2,450,000 VND paid to the account held by TRAN MINH QUANG. Status time in the recording: 10 Dec 2026, 18:32 UTC.")).toBeVisible()
  expect(document.title).toBe('Payment passport · INV-2026-0412 · Countersign')
  expect(screen.getByText('Gaian rate')).toBeVisible()
  expect(screen.getByText('Effective rate (VND per USDC paid, fees included)')).toBeVisible()
  expect(await screen.findByText('No independent oracle rate for VND. Reflector covers PHP, BRL, ARS, PEN, COP.')).toBeVisible()
  expect(createBatch).not.toHaveBeenCalled()
  expect(approveBatch).not.toHaveBeenCalled()
  expect(startPayout).not.toHaveBeenCalled()
})

it('uses meta to omit both replay labels in live mode with the same recorded events', async () => {
  const getMeta = vi.fn<CountersignApi['getMeta']>().mockResolvedValue({
    mode: 'live', network: 'testnet', recordedAt: null, recording: null,
  })
  renderAt(timelinePath, { ...fixturesApi, getMeta })
  expect(await screen.findByRole('link', { name: 'Open payment passport' })).toBeVisible()
  expect(getMeta).toHaveBeenCalledOnce()
  expect(screen.queryByText(replayNotice)).not.toBeInTheDocument()
  expect(screen.queryByText(/Replaying recorded run/)).not.toBeInTheDocument()
  expect(screen.getByText('Live · sandbox providers')).toBeVisible()
})

it.each([
  ['with the paid amount from the index', fixturesApi.listPassports, 'paid 95.84 USDC · ceiling 100.00 USDC'],
  ['with a labeled ceiling when the index has no matching record', async () => [], 'ceiling 100.00 USDC'],
] as const)('shows a completed payout subtitle %s', async (_title, listPassports, amount) => {
  const getPassport = vi.fn(fixturesApi.getPassport)
  renderAt(timelinePath, {
    ...fixturesApi,
    listPassports,
    getPassport,
    getMeta: async () => ({ ...(await fixturesApi.getMeta()), mode: 'live' }),
  })
  expect(await screen.findByText(`INV-2026-0412 · Tran Minh Quang · 2,450,000 VND · ${amount}`)).toBeVisible()
  expect(getPassport).not.toHaveBeenCalled()
})

it('keeps approval disabled when meta fails and lets the visitor retry', async () => {
  const getMeta = vi.fn<CountersignApi['getMeta']>()
    .mockRejectedValueOnce(new Error('offline'))
    .mockImplementationOnce(fixturesApi.getMeta)
  const createBatch = vi.fn(fixturesApi.createBatch)
  renderAt('/app/', { ...fixturesApi, getMeta, createBatch })
  expect(await screen.findByText('Could not verify the app mode.')).toBeVisible()
  const approve = screen.getByRole('button', { name: 'Approve batch' })
  await userEvent.click(await screen.findByRole('checkbox', { name: 'Include INV-2026-0418 in batch' }))
  expect(approve).toBeDisabled()
  expect(createBatch).not.toHaveBeenCalled()
  await userEvent.click(screen.getByRole('button', { name: 'Retry app mode' }))
  expect(await screen.findByText(replayNotice)).toBeVisible()
  expect(approve).toBeDisabled()
})

it('lists paid passports and handles empty and retryable API results', async () => {
  const listPassports = vi.fn<CountersignApi['listPassports']>()
    .mockRejectedValueOnce(new Error('offline'))
    .mockImplementationOnce(fixturesApi.listPassports)
  const index = renderAt('/app/passports', { ...fixturesApi, listPassports, getMeta: async () => ({ ...(await fixturesApi.getMeta()), mode: 'live' }) })
  expect(await screen.findByRole('alert')).toHaveTextContent('Could not load passports.')
  await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
  expect(await screen.findByRole('link', { name: 'INV-2026-0412' })).toHaveAttribute('href', passportPath)
  expect(screen.getByRole('link', { name: 'Passports' })).toHaveAttribute('aria-current', 'page')
  expect(screen.getByRole('columnheader', { name: 'Date paid' })).toHaveClass('text-xs', 'text-muted-foreground')
  expect(screen.getByRole('columnheader', { name: 'USDC' })).toHaveClass('text-xs', 'text-muted-foreground', 'text-right')
  index.unmount()

  renderAt('/app/passports', { ...fixturesApi, listPassports: async () => [] })
  expect(await screen.findByText('No payment passports yet.')).toBeVisible()
  expect(screen.queryByRole('link', { name: 'INV-2026-0412' })).not.toBeInTheDocument()
})

it('shows approval sources in chronological order across time zones', async () => {
  const passport = await fixturesApi.getPassport(recordedPassport.payoutId)
  renderAt(passportPath, {
    ...fixturesApi,
    getPassport: async () => ({
      ...passport,
      approvals: [
        { approver: 'Second signer', at: '2026-12-10T11:00:00-03:00', source: 'fystack', kind: 'custody', ceilingUsdc: null },
        { approver: 'Price approver', at: '2026-12-10T18:31:45Z', source: 'countersign', kind: 'reapproval', ceilingUsdc: '1.3362002' },
        { approver: 'First signer', at: '2026-12-10T18:00:00+05:00', source: 'countersign', kind: 'batch', ceilingUsdc: passport.usdcAmount },
      ],
    }),
  })

  const heading = await screen.findByRole('heading', { name: 'Approvals' })
  const approvals = within(heading.parentElement!).getAllByRole('listitem')
  expect(approvals[0]).toHaveTextContent('First signer')
  expect(approvals[0]).toHaveTextContent('Batch · Approved ceiling 95.85 USDC')
  expect(approvals[1]).toHaveTextContent('Second signer')
  expect(approvals[1]).toHaveTextContent('Fystack withdrawal')
  expect(approvals[2]).toHaveTextContent('Re-approved · Approved ceiling 1.34 USDC')
})

it('opens a direct passport, copies its reference, offers a fixture CSV and invokes print', async () => {
  const print = vi.spyOn(window, 'print').mockImplementation(() => {})
  const user = userEvent.setup()
  const copy = vi.spyOn(navigator.clipboard, 'writeText')
  renderAt(passportPath)
  expect(screen.getByText('Loading payment passport…')).toBeVisible()
  expect(await screen.findByText('2,450,000 VND')).toBeVisible()
  for (const value of [
    'Paid', '95.84 USDC', recordedPassport.vop.invoiceName, recordedPassport.vop.bankName,
    'Match', recordedPassport.approvals[0].approver, recordedPassport.memo, recordedPassport.orderId,
    'No independent oracle rate for VND. Reflector covers PHP, BRL, ARS, PEN, COP.', '25,804.9999 VND per USDC', recordedPassport.statusSources.stellar,
    recordedPassport.statusSources.gaian, 'Invoice QR hash and payout ID', '4.1552020 USDC', 'Returned to treasury',
  ]) expect(screen.getAllByText(value)[0]).toBeVisible()
  expect(screen.getByText('10 Dec 2026, 18:31 UTC')).toHaveAttribute('datetime', recordedPassport.approvals[0].at)

  for (const [hash, url] of [
    [recordedPassport.treasuryToVaultTx, recordedPassport.treasuryToVaultUrl],
    [recordedPassport.vaultToGaianTx, recordedPassport.vaultToGaianUrl],
    [recordedPassport.remainderTx, recordedPassport.remainderUrl],
  ]) {
    const tx = screen.getByRole('link', { name: hash })
    expect(tx).toHaveAttribute('href', url)
    expect(tx).toHaveAttribute('target', '_blank')
    expect(tx).not.toHaveTextContent(hash)
  }
  expect(within(screen.getByRole('navigation', { name: 'Breadcrumb' })).getByRole('link', { name: 'Passports' })).toHaveAttribute('href', '/app/passports')
  expect(screen.queryByText('Payout ID')).not.toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'Copy identifier' }))
  expect(copy).toHaveBeenCalledWith(recordedPassport.payoutId)
  const csv = screen.getByRole('link', { name: 'Download CSV' })
  expect(csv).toHaveAttribute('download', `passport-${recordedPassport.payoutId}.csv`)
  expect(csv.getAttribute('href')).toBe(fixturesApi.passportCsvUrl(recordedPassport.payoutId))
  const [header, row] = decodeURIComponent(csv.getAttribute('href') ?? '').split('\r\n')
  expect(header).toContain('"statusSources.stellar"')
  expect(row).toContain(`"${recordedPassport.referenceLine}"`)
  const details = screen.getByText('Details').closest('details')
  expect(details).not.toHaveAttribute('open')
  expect(JSON.parse(details?.querySelector('pre')?.textContent ?? '')).toEqual(recordedPassport)
  await user.click(screen.getByRole('button', { name: 'Copy reference' }))
  expect(copy).toHaveBeenCalledWith(recordedPassport.referenceLine)
  expect(await screen.findByText('Reference copied.')).toBeVisible()
  fireEvent.click(screen.getByRole('button', { name: 'Print' }))
  expect(print).toHaveBeenCalledOnce()
})

it('distinguishes a server error from 404 and recovers on retry', async () => {
  const getPassport = vi.fn<CountersignApi['getPassport']>()
    .mockRejectedValueOnce(new Error('offline'))
    .mockImplementationOnce(fixturesApi.getPassport)
  renderAt(passportPath, { ...fixturesApi, getPassport })
  expect(await screen.findByRole('alert')).toHaveTextContent('Could not load the payment passport.')
  await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
  expect(await screen.findByRole('link', { name: 'Download CSV' })).toBeVisible()
  expect(getPassport).toHaveBeenCalledTimes(2)
})

it('uses the HTTP CSV endpoint for live data and treats HTTP 404 as an empty passport', async () => {
  const meta = { mode: 'live', network: 'testnet', recordedAt: null, recording: null }
  const request = vi.fn()
    .mockImplementation(async (url: string) => {
      if (url === '/api/meta') return Response.json(meta)
      if (url === `/api/passports/${recordedPassport.payoutId}`) return Response.json(recordedPassport)
      return Response.json({ detail: 'Completed payout passport not found' }, { status: 404 })
    })
  vi.stubGlobal('fetch', request)
  const success = renderAt(passportPath, httpApi)
  expect(await screen.findByRole('link', { name: 'Download CSV' })).toHaveAttribute('href', `${passportPath.replace('/app/', '/api/')}/csv`)
  success.unmount()

  renderAt('/app/passports/unknown', httpApi)
  expect(await screen.findByText('No passport for this payout yet')).toBeVisible()
  expect(screen.queryByRole('link', { name: 'Download CSV' })).not.toBeInTheDocument()
})

it('opens the review directly from the recorded Batch link', async () => {
  renderAt('/app/batches#batch-batch-match')
  expect(await screen.findByRole('dialog', { name: 'Recorded batch approval' })).toBeVisible()
})

it('uses the bank holder and status reception time in the live passport with only an effective rate', async () => {
  renderAt(passportPath, {
    ...fixturesApi,
    getMeta: async () => ({ ...await fixturesApi.getMeta(), mode: 'live' }),
    getPassport: async (id) => {
      const passport = await fixturesApi.getPassport(id)
      return { ...passport, fx: { ...passport.fx, gaianRate: null } }
    },
  })
  expect(await screen.findByText('Gaian reports 2,450,000 VND paid to the account held by TRAN MINH QUANG. Countersign received this status at 10 Dec 2026, 18:32 UTC.')).toBeVisible()
  expect(screen.getByText('Effective rate (VND per USDC paid, fees included)')).toBeVisible()
  expect(screen.queryByText('Gaian rate')).not.toBeInTheDocument()
})
