import { ArrowRight, CircleAlert, CircleCheck, CircleDot, CircleX, Clock, type LucideIcon } from 'lucide-react'
import type { ReactNode } from 'react'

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
const link = 'inline-flex min-h-8 items-center gap-1.5 rounded-sm text-sm font-medium text-info underline-offset-4 hover:underline focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2'

export function BatchTable({ rows, label, renderReview }: {
  rows: BatchRow[]
  label: string
  renderReview?: (row: BatchRow) => ReactNode
}) {
  return (
    <div className="border-y [&>[data-slot=table-container]]:overflow-visible">
      <Table role="table" aria-label={label} className="max-md:block md:table-fixed">
        <TableHeader role="rowgroup" className="bg-muted max-md:sr-only">
          <TableRow role="row" className="hover:bg-muted">
            <TableHead role="columnheader" scope="col" className={column}>Invoices</TableHead>
            <TableHead role="columnheader" scope="col" className={`${column} w-36`}>Status</TableHead>
            <TableHead role="columnheader" scope="col" className={`${column} w-20 text-right`}>Approvals</TableHead>
            <TableHead role="columnheader" scope="col" className={`${column} w-28 text-right`}>USDC ceiling</TableHead>
            <TableHead role="columnheader" scope="col" className={`${column} w-28 text-right`}>USDC quote</TableHead>
            <TableHead role="columnheader" scope="col" className={`${column} w-40`}>Records</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody role="rowgroup" className="max-md:block">
          {rows.map((row) => {
            const { label: status, Icon, tone } = statuses[row.batch.status]
            return (
              <TableRow key={row.batch.id} id={`batch-${row.batch.id}`} role="row" className="max-md:grid max-md:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_minmax(min-content,auto)] max-md:items-start max-md:gap-x-2 max-md:gap-y-3 max-md:px-2 max-md:py-3 md:h-10">
                <TableCell role="cell" className="max-md:col-span-2 max-md:p-0">
                  <ul className="space-y-1">
                    {row.invoices.map(({ id, invoiceNumber, supplier }) => (
                      <li key={id}>
                        <span className="block truncate font-mono text-xs text-muted-foreground" title={invoiceNumber}>{invoiceNumber}</span>
                        {supplier && <span className="block truncate font-medium" title={supplier}>{supplier}</span>}
                      </li>
                    ))}
                  </ul>
                </TableCell>
                <TableCell role="cell" className="max-md:justify-self-end max-md:p-0">
                  <Badge variant="outline" className={`h-6 overflow-visible rounded-md ${tone}`}><Icon aria-hidden />{status}</Badge>
                </TableCell>
                <TableCell role="cell" className="font-medium tabular-nums max-md:p-0 md:text-right">
                  <span className="block text-xs font-normal text-muted-foreground md:hidden">Approvals</span>
                  {row.approvals}
                </TableCell>
                <TableCell role="cell" className="font-medium whitespace-normal tabular-nums wrap-anywhere max-md:p-0 md:text-right">
                  <span className="block text-xs font-normal text-muted-foreground md:hidden">USDC ceiling</span>
                  {row.ceiling}
                </TableCell>
                <TableCell role="cell" className="text-right font-medium whitespace-normal tabular-nums wrap-anywhere max-md:p-0">
                  <span className="block text-xs font-normal text-muted-foreground md:hidden">USDC quote</span>
                  {row.quote ?? '—'}
                </TableCell>
                <TableCell role="cell" className="max-md:col-span-3 max-md:p-0">
                  <div className="flex flex-wrap items-center gap-x-3 md:flex-col md:items-start">
                    {renderReview?.(row)}
                    {row.timelineUrl && <a className={link} href={row.timelineUrl}>Payout timeline<ArrowRight aria-hidden className="size-3" /></a>}
                    {row.passportUrl && <a className={link} href={row.passportUrl}>Passport<ArrowRight aria-hidden className="size-3" /></a>}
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
