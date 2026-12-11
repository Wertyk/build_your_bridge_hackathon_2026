import { CircleAlert, CircleCheck, CircleDot, CircleX, Clock, type LucideIcon } from 'lucide-react'
import type { ReactNode } from 'react'

import { Details } from '@/components/ui/details'
import { OutcomeBadge } from '@/components/outcome-badge'
import { BatchRowRecords } from '@/features/approve/components/BatchRowRecords'
import { Badge } from '@/components/ui/badge'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'

import type { BatchRow } from '../hooks/useBatches'

const statuses: Record<BatchRow['batch']['status'], { label: string; Icon: LucideIcon; tone: string }> = {
  awaiting_approval: { label: 'Awaiting approval', Icon: Clock, tone: 'border-warning/35 bg-warning/10 text-warning' },
  approved: { label: 'Approved', Icon: CircleCheck, tone: 'border-success/35 bg-success/10 text-success' },
  paying: { label: 'Paying', Icon: CircleDot, tone: 'border-info/35 bg-info/10 text-info' },
  paid: { label: 'Paid', Icon: CircleCheck, tone: 'border-success/35 bg-success/10 text-success' },
  partially_paid: { label: 'Partly paid', Icon: CircleAlert, tone: 'border-warning/35 bg-warning/10 text-warning' },
  needs_decision: { label: 'Needs a decision', Icon: CircleAlert, tone: 'border-warning/35 bg-warning/10 text-warning' },
  failed: { label: 'Failed', Icon: CircleX, tone: 'border-danger/35 bg-danger/10 text-danger' },
  cancelled: { label: 'Cancelled', Icon: CircleX, tone: 'border-danger/35 bg-danger/10 text-danger' },
}

const column = 'text-xs text-muted-foreground'

export function BatchTable({ rows, label, renderReview }: {
  rows: BatchRow[]
  label: string
  renderReview?: (row: BatchRow) => ReactNode
}) {
  return (
    <div className="border-y [&>[data-slot=table-container]]:overflow-visible">
      <Table role="table" aria-label={label} className="max-xl:block xl:table-fixed">
        <TableHeader role="rowgroup" className="bg-muted max-xl:sr-only">
          <TableRow role="row" className="hover:bg-muted">
            <TableHead role="columnheader" scope="col" className={column}>Invoices</TableHead>
            <TableHead role="columnheader" scope="col" className={`${column} w-36`}>Status</TableHead>
            <TableHead role="columnheader" scope="col" className={`${column} w-40`}>Approvals</TableHead>
            <TableHead role="columnheader" scope="col" className={`${column} w-32 text-right`}>Approved ceiling</TableHead>
            <TableHead role="columnheader" scope="col" className={`${column} w-32 text-right`}>USDC</TableHead>
            <TableHead role="columnheader" scope="col" className={`${column} w-40`}>Actions</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody role="rowgroup" className="max-xl:block">
          {rows.map((row) => {
            const { label: status, Icon, tone } = statuses[row.batch.status]
            return (
              <TableRow key={row.batch.id} id={`batch-${row.batch.id}`} role="row" className="max-xl:grid max-xl:grid-cols-2 max-xl:items-start max-xl:gap-x-2 max-xl:gap-y-3 max-xl:px-2 max-xl:py-3 xl:h-10 xl:[&>td]:align-top">
                <TableCell role="cell" className="max-xl:col-span-2 max-xl:p-0">
                  {row.fiat && <p className="mb-1 font-semibold tabular-nums">{row.fiat}</p>}
                  <ul className="space-y-1">
                    {row.invoices.map(({ id, invoice, record }) => (
                      <li key={id} className="flex flex-wrap items-baseline gap-x-2 gap-y-1 whitespace-normal">
                        <span className={`text-xs wrap-anywhere text-muted-foreground ${invoice?.hasInvoiceNumber ? 'font-mono' : ''}`}>{invoice?.invoiceNumber ?? id}</span>
                        {invoice && <span className="font-medium wrap-anywhere">{invoice.supplier}</span>}
                        {record && <div className="basis-full"><BatchRowRecords record={record} invoice={invoice?.accessibleName ?? id} /></div>}
                        {!record && invoice && <OutcomeBadge outcome={invoice.outcome} />}
                      </li>
                    ))}
                  </ul>
                </TableCell>
                <TableCell role="cell" className="max-xl:col-span-2 max-xl:p-0">
                  <Badge variant="outline" className={`h-6 overflow-visible rounded-md ${tone}`}><Icon aria-hidden />{status}</Badge>
                </TableCell>
                <TableCell role="cell" className="align-top whitespace-normal max-xl:p-0">
                  <span className="block text-xs text-muted-foreground xl:hidden">Approvals</span>
                  {row.approvals.length ? (
                    <ul className="space-y-1">
                      {row.approvals.map(({ approver, at, time, reapproved }, index) => (
                        <li key={`${approver}:${at}:${index}`} className="wrap-anywhere">
                          <span className="font-medium">{approver}</span>
                          <time dateTime={at} className="block text-xs text-muted-foreground tabular-nums">{time}{reapproved && ' · re-approved'}</time>
                        </li>
                      ))}
                    </ul>
                  ) : <span className="text-xs text-muted-foreground">No approvals yet</span>}
                </TableCell>
                <TableCell role="cell" className="font-medium whitespace-normal tabular-nums wrap-anywhere max-xl:p-0 xl:text-right">
                  <span className="block text-xs font-normal text-muted-foreground xl:hidden">Approved ceiling</span>
                  {row.ceiling}
                  {row.reapproved && <span className="block text-xs text-muted-foreground">re-approved</span>}
                  <Details className="mt-1 xl:[&>summary]:ml-auto"><p className="text-xs text-muted-foreground">{row.exactCeiling}</p></Details>
                </TableCell>
                <TableCell role="cell" className="font-medium whitespace-normal tabular-nums wrap-anywhere max-xl:p-0 xl:text-right">
                  <span className="block text-xs font-normal text-muted-foreground">{row.paid ? 'Paid' : 'Indicative quote'}</span>
                  {row.paid ?? row.quote ?? '—'}
                </TableCell>
                <TableCell role="cell" className="max-xl:col-span-2 max-xl:p-0">
                  <div className="flex flex-wrap items-center gap-x-3 xl:flex-col xl:items-start">
                    {renderReview?.(row)}
                  </div>
                </TableCell>
              </TableRow>
            )
          })}
        </TableBody>
      </Table>
    </div>
  )
}
