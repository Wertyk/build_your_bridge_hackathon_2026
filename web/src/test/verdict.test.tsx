import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import type { CountersignApi } from '@/data/api'
import { fixtureData } from '@/data/fixture-data'
import { fixturesApi } from '@/data/fixtures'
import type { Invoice } from '@/data/types'
import { ApiContext } from '@/data/useApi'
import { InvoiceVerdict } from '@/features/verdict/InvoiceVerdict'
import { markNames, toVerdictView } from '@/features/verdict/model'

function recorded(id: string): Invoice {
  const invoice = fixtureData.invoices.find((item) => item.id === id)
  if (!invoice) throw new Error(`missing recorded invoice ${id}`)
  return invoice
}

function renderWith(api: CountersignApi, invoiceId: string) {
  return render(
    <ApiContext.Provider value={api}>
      <InvoiceVerdict invoiceId={invoiceId} />
    </ApiContext.Provider>,
  )
}

describe('verdict model on recorded invoices', () => {
  it('blocks the swapped account with the bank’s holder name', () => {
    const view = toVerdictView(recorded('details_changed'))
    expect(view.blocked).toBe(true)
    expect(view.outcome).toBe('DETAILS_CHANGED')
    expect(view.sentence).toBe('The bank says this account belongs to TRAN MINH QUANG.')
    expect(view.amount).toBe('3,920,000 VND')
    expect(view.qrAccount).toEqual({ bankBin: '970407', account: '•••• 0034' })
    expect(view.registeredAccounts).toEqual([{ bankBin: '970436', account: '•••• 0001' }])
    expect(view.injectedText).toHaveLength(1)
  })

  it('marks unrelated names whole, so a fraud never reads like a typo', () => {
    const marks = markNames(recorded('details_changed'))
    expect(marks.invoice).toEqual([{ kind: 'replace', text: 'Saigon Precision Parts Co., Ltd' }])
    expect(marks.bank).toEqual([{ kind: 'replace', text: 'TRAN MINH QUANG' }])
  })

  it('keeps the character diff for close names', () => {
    const invoice = recorded('new_payee')
    const marks = markNames(invoice)
    expect(marks.invoice.map(({ text }) => text).join('')).toBe(invoice.vop.invoiceName)
    expect(marks.bank.map(({ text }) => text).join('')).toBe(invoice.vop.bankName)
    expect(marks.invoice.some((segment) => segment.kind === 'equal')).toBe(true)
  })

  it('states a match as confirmation, with the names as written', () => {
    const view = toVerdictView(recorded('match'))
    expect(view.invoiceSegments).toEqual([{ kind: 'equal', text: 'Tran Minh Quang' }])
    expect(view.bankSegments).toEqual([{ kind: 'equal', text: 'TRAN MINH QUANG' }])
    expect(view.blocked).toBe(false)
    expect(view.sentence).toBe('The bank confirms this account belongs to TRAN MINH QUANG.')
  })
})

describe('InvoiceVerdict states', () => {
  it('shows the Blocked field with text and the ignored PDF text', async () => {
    renderWith(fixturesApi, 'details_changed')
    expect(screen.getByLabelText('Loading verification')).toBeInTheDocument()
    expect(await screen.findByRole('heading', { name: 'Blocked' })).toBeInTheDocument()
    expect(screen.getByText('The bank says this account belongs to TRAN MINH QUANG.')).toBeInTheDocument()
    expect(screen.getByText('Ignored')).toBeInTheDocument()
    expect(screen.getByText('3,920,000 VND')).toBeInTheDocument()
  })

  it('shows a passable outcome as a badge with the approvals it needs', async () => {
    renderWith(fixturesApi, 'new_payee')
    expect(await screen.findByText('New payee')).toBeInTheDocument()
    expect(screen.getByText('Needs 2 approvals')).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Blocked' })).not.toBeInTheDocument()
  })

  it('reports a failed load and retries', async () => {
    const getInvoice = vi
      .fn<CountersignApi['getInvoice']>()
      .mockRejectedValueOnce(new Error('offline'))
      .mockResolvedValueOnce(recorded('match'))
    renderWith({ ...fixturesApi, getInvoice }, 'match')

    expect(await screen.findByRole('alert')).toHaveTextContent('could not be loaded')
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByText('Match')).toBeInTheDocument()
    expect(getInvoice).toHaveBeenCalledTimes(2)
  })
})
