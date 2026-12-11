import { CircleCheck } from 'lucide-react'

import { TransactionLink } from '@/components/transaction-link'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'

import type { PassportRow } from '../hooks/usePassports'

const columns = ['Date paid', 'Invoice', 'Supplier', 'Fiat', 'USDC', 'Payment transaction']
const number = 'text-right tabular-nums whitespace-normal max-md:p-0'

export function PassportTable({ rows }: { rows: PassportRow[] }) {
  return (
    <div className="border-y [&>[data-slot=table-container]]:overflow-visible">
      <Table role="table" aria-label="Passports" className="max-lg:block">
        <TableHeader role="rowgroup" className="bg-muted max-lg:sr-only">
          <TableRow role="row">
            {columns.map((label) => (
              <TableHead
                key={label}
                scope="col"
                role="columnheader"
                className={`text-xs text-muted-foreground ${label === 'Fiat' || label === 'USDC' ? 'text-right' : ''}`}
              >
                {label}
              </TableHead>
            ))}
          </TableRow>
        </TableHeader>
        <TableBody role="rowgroup" className="max-lg:block">
          {rows.map((row) => (
            <TableRow key={row.id} role="row" className="group relative max-lg:grid max-lg:grid-cols-[minmax(0,1fr)_auto] max-lg:items-center max-lg:gap-x-3 max-lg:gap-y-2 max-lg:p-3 lg:h-10">
              <TableCell role="cell" className="max-lg:col-span-2 max-lg:p-0">
                <span className="inline-flex items-center gap-1.5 text-xs text-muted-foreground">
                  <CircleCheck aria-hidden className="size-4 shrink-0 text-success" />
                  {row.at ? <time dateTime={row.at}>{row.date}</time> : 'Paid · time unavailable'}
                </span>
              </TableCell>
              <TableCell role="cell" className="max-lg:p-0">
                <a href={row.href} className="font-mono text-xs text-info underline underline-offset-4 after:absolute after:inset-0 after:content-['']">{row.invoiceNumber}</a>
              </TableCell>
              <TableCell role="cell" className="whitespace-normal wrap-anywhere max-lg:col-start-1 max-lg:row-start-3 max-lg:p-0">{row.supplier}</TableCell>
              <TableCell role="cell" className={`${number} max-lg:col-start-2 max-lg:row-start-2 max-lg:p-0`}>{row.fiat}</TableCell>
              <TableCell role="cell" className={`${number} max-lg:col-start-2 max-lg:row-start-3 max-lg:p-0`}>{row.usdc}</TableCell>
              <TableCell role="cell" className="max-lg:col-span-2 max-lg:p-0">
                <span className="relative"><TransactionLink hash={row.hash} url={row.paymentUrl} /></span>
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  )
}
