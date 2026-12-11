import { CircleAlert, CircleCheck, CircleDot, CircleX, Clock, Layers, ShieldX } from 'lucide-react'

import { OutcomeBadge } from '@/components/outcome-badge'
import { Checkbox } from '@/components/ui/checkbox'
import { Skeleton } from '@/components/ui/skeleton'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { ToggleGroup, ToggleGroupItem } from '@/components/ui/toggle-group'
import { BatchApproval } from '@/features/approve/components/BatchApproval'
import type { InboxRow, useInbox, useInboxBatch } from '../hooks/useInbox'

const tableLayout = 'max-md:block md:table-fixed md:[&_td]:py-0'
const rowLayout = 'max-md:grid max-md:grid-cols-[2rem_minmax(0,1fr)_auto] max-md:items-center max-md:gap-x-3 max-md:gap-y-1.5 max-md:px-3 max-md:py-3 md:h-10'
const cellLayout = 'max-md:p-0'
const selectionCell = 'max-md:row-span-3 max-md:self-center max-md:p-0'
const lifecycleIcons = {
  open: Clock, in_batch: Layers, paying: CircleDot, paid: CircleCheck, needs_decision: CircleAlert,
  blocked: ShieldX, cancelled: CircleX, failed: CircleX,
}
const numberCell = 'max-md:col-span-2 max-md:p-0'

function InvoiceColumns() {
  return (
    <TableHeader role="rowgroup" className="bg-muted max-md:sr-only">
      <TableRow role="row" className="hover:bg-muted">
        <TableHead scope="col" role="columnheader" className="w-9">
          <span className="sr-only">Include in batch</span>
        </TableHead>
        <TableHead scope="col" role="columnheader" className="w-[7.25rem] text-xs text-muted-foreground">Invoice</TableHead>
        <TableHead scope="col" role="columnheader" className="text-xs text-muted-foreground">Supplier</TableHead>
        <TableHead scope="col" role="columnheader" className="w-[8.5rem] text-right text-xs text-muted-foreground">Amount (VND)</TableHead>
        <TableHead scope="col" role="columnheader" className="w-[8.5rem] text-xs text-muted-foreground">Check</TableHead>
        <TableHead scope="col" role="columnheader" className="w-[8.25rem] text-xs text-muted-foreground">Approvals</TableHead>
      </TableRow>
    </TableHeader>
  )
}

type InboxTableProps = {
  rows: InboxRow[]
  selectedId?: string
  onSelect: (id: string, reveal: boolean) => void
}

export function InboxFilters({ inbox }: { inbox: Extract<ReturnType<typeof useInbox>, { status: 'ready' }> }) {
  return (
    <ToggleGroup
      aria-label="Invoice status"
      value={[inbox.filter]}
      onValueChange={inbox.selectFilter}
      spacing={0}
      className="mb-4 grid w-full grid-cols-2 gap-0 rounded-md border bg-muted sm:flex sm:w-fit"
    >
      {inbox.filters.map(({ id, label, count }) => (
        <ToggleGroupItem key={id} value={id} className="min-h-11 gap-1.5 rounded-none px-3 text-xs data-pressed:bg-background data-pressed:font-semibold md:min-h-8">
          {label} <span className="tabular-nums text-muted-foreground">{count}</span>
        </ToggleGroupItem>
      ))}
    </ToggleGroup>
  )
}

export function InboxTable({ batch, ...props }: InboxTableProps & { batch: ReturnType<typeof useInboxBatch> }) {
  return (
    <div className="min-w-0">
      <BatchApproval approval={batch.approval} selectionLabel={batch.selectionLabel} />
      <InvoiceTable
        {...props}
        includedIds={batch.selectedIds}
        onInclude={batch.setIncluded}
        readOnly={batch.approval.readOnly}
      />
    </div>
  )
}

function InvoiceTable({
  rows,
  selectedId,
  onSelect,
  includedIds,
  onInclude,
  readOnly,
}: InboxTableProps & {
  includedIds: string[]
  onInclude: (id: string, include: boolean) => void
  readOnly: boolean
}) {
  return (
    <div className="border-y [&>[data-slot=table-container]]:overflow-visible">
      <Table role="table" aria-label="Invoices" className={tableLayout}>
        <InvoiceColumns />
        <TableBody role="rowgroup" className="max-md:block">
          {rows.map((row) => {
            const selected = row.id === selectedId
            const included = includedIds.includes(row.id)
            const Icon = lifecycleIcons[row.status]
            const reason = readOnly ? 'Read-only replay' : row.status !== 'open' ? row.lifecycle : row.blocked ? 'Blocked' : undefined
            return (
              <TableRow
                key={row.id}
                role="row"
                onClick={() => onSelect(row.id, true)}
                className={`${rowLayout} relative cursor-pointer ${included ? 'data-[state=selected]:bg-accent data-[state=selected]:hover:bg-accent' : selected ? 'bg-muted hover:bg-muted' : ''}`}
                data-state={included ? 'selected' : undefined}
              >
                <TableCell role="cell" className={selectionCell} onClick={(event) => event.stopPropagation()}>
                  <Checkbox
                    render={<button type="button" />}
                    nativeButton
                    aria-label={`Include ${row.accessibleName} in batch`}
                    aria-description={reason}
                    title={reason}
                    disabled={Boolean(reason) || row.blocked}
                    checked={included}
                    onCheckedChange={(checked) => onInclude(row.id, checked)}
                    className="z-10 rounded-md bg-background max-md:after:-inset-3.5 focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 data-checked:border-foreground data-checked:bg-foreground data-checked:text-background"
                  />
                </TableCell>
                <TableCell role="cell" className={numberCell}>
                  <button
                    type="button"
                    aria-current={selected || undefined}
                    aria-controls="invoice-verdict"
                    aria-label={`Review invoice ${row.accessibleName}`}
                    title={row.invoiceNumber}
                    className={`block min-h-11 max-w-full cursor-pointer rounded-sm text-left text-xs whitespace-normal after:absolute after:inset-0 md:min-h-8 ${row.hasInvoiceNumber ? 'font-mono' : 'text-muted-foreground'}`}
                  >
                    {row.invoiceNumber}
                  </button>
                </TableCell>
                <TableCell role="cell" className="whitespace-normal wrap-anywhere max-md:p-0 max-md:font-medium">
                  <span title={row.supplier}>{row.supplier}</span>
                </TableCell>
                <TableCell
                  role="cell"
                  className="text-right font-medium whitespace-normal tabular-nums wrap-anywhere max-md:max-w-36 max-md:p-0"
                >
                  {row.amount}
                </TableCell>
                <TableCell role="cell" className={cellLayout}>
                  <OutcomeBadge outcome={row.outcome} />
                </TableCell>
                <TableCell role="cell" className="text-xs whitespace-normal text-muted-foreground max-md:p-0 max-md:text-right">
                  <span className={`inline-flex max-w-full items-center gap-1 ${row.status === 'needs_decision' ? 'font-medium text-warning' : ''}`}>
                    <Icon aria-hidden className="size-3.5 shrink-0" />
                    {row.paidAt ? <time dateTime={row.paidAt.at} title={row.paidAt.label}>{row.lifecycle}</time> : row.lifecycle}
                  </span>
                  {row.record && (
                    <a href={row.record.href} onClick={(event) => event.stopPropagation()} className="relative z-10 flex min-h-11 items-center text-info underline underline-offset-2 max-md:justify-end md:min-h-0">{row.record.label}</a>
                  )}
                </TableCell>
              </TableRow>
            )
          })}
        </TableBody>
      </Table>
    </div>
  )
}

export function InboxTableSkeleton() {
  return (
    <div role="status" className="border-y">
      <span className="sr-only">Loading invoices…</span>
      <div aria-hidden className="[&>[data-slot=table-container]]:overflow-visible">
        <Table className={tableLayout}>
          <InvoiceColumns />
          <TableBody className="max-md:block">
            {[0, 1, 2].map((row) => (
              <TableRow key={row} className={`${rowLayout} hover:bg-transparent`}>
                <TableCell className={selectionCell}>
                  <Skeleton className="size-4 motion-reduce:animate-none" />
                </TableCell>
                <TableCell className={numberCell}>
                  <Skeleton className="h-3 w-24 motion-reduce:animate-none" />
                </TableCell>
                <TableCell className={cellLayout}>
                  <Skeleton className="h-4 w-4/5 max-w-36 motion-reduce:animate-none" />
                </TableCell>
                <TableCell className={cellLayout}>
                  <Skeleton className="ml-auto h-4 w-24 motion-reduce:animate-none" />
                </TableCell>
                <TableCell className={cellLayout}>
                  <Skeleton className="h-6 w-24 motion-reduce:animate-none" />
                </TableCell>
                <TableCell className={cellLayout}>
                  <Skeleton className="h-3 w-16 motion-reduce:animate-none max-md:ml-auto" />
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
    </div>
  )
}
