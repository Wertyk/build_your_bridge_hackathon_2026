import { OutcomeBadge } from '@/components/outcome-badge'
import { Checkbox } from '@/components/ui/checkbox'
import { Skeleton } from '@/components/ui/skeleton'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { BatchApproval } from '@/features/approve/components/BatchApproval'
import type { InboxRow, useInboxBatch } from '../hooks/useInbox'

const tableLayout = 'max-md:block md:table-fixed md:[&_td]:py-0'
const rowLayout = 'max-md:grid max-md:grid-cols-[1.25rem_minmax(0,1fr)_auto] max-md:items-center max-md:gap-x-3 max-md:gap-y-1.5 max-md:px-3 max-md:py-3 md:h-10'
const cellLayout = 'max-md:p-0'
const selectionCell = 'max-md:row-span-3 max-md:self-center max-md:p-0'
const numberCell = 'max-md:col-span-2 max-md:p-0'

function InvoiceColumns() {
  return (
    <TableHeader role="rowgroup" className="bg-muted max-md:sr-only">
      <TableRow role="row" className="hover:bg-muted">
        <TableHead scope="col" role="columnheader" className="w-9">
          <span className="sr-only">Include in batch</span>
        </TableHead>
        <TableHead scope="col" role="columnheader" className="w-28 text-xs text-muted-foreground">Invoice</TableHead>
        <TableHead scope="col" role="columnheader" className="text-xs text-muted-foreground">Supplier</TableHead>
        <TableHead scope="col" role="columnheader" className="w-[8.5rem] text-right text-xs text-muted-foreground">Amount</TableHead>
        <TableHead scope="col" role="columnheader" className="w-36 text-xs text-muted-foreground">Check</TableHead>
        <TableHead scope="col" role="columnheader" className="w-20 text-xs text-muted-foreground">Approvals</TableHead>
      </TableRow>
    </TableHeader>
  )
}

type InboxTableProps = {
  rows: InboxRow[]
  selectedId: string
  onSelect: (id: string) => void
}

export function InboxTable({ batch, ...props }: InboxTableProps & { batch: ReturnType<typeof useInboxBatch> }) {
  return (
    <div className="min-w-0">
      <BatchApproval approval={batch.approval} />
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
            return (
              <TableRow
                key={row.id}
                role="row"
                onClick={() => onSelect(row.id)}
                className={`${rowLayout} cursor-pointer data-[state=selected]:bg-accent data-[state=selected]:hover:bg-accent`}
                data-state={selected || included ? 'selected' : undefined}
              >
                <TableCell role="cell" className={selectionCell} onClick={(event) => event.stopPropagation()}>
                  <Checkbox
                    render={<button type="button" />}
                    nativeButton
                    aria-label={`Include ${row.invoiceNumber} in batch`}
                    disabled={readOnly || row.blocked}
                    checked={included}
                    onCheckedChange={(checked) => onInclude(row.id, checked)}
                    className="rounded-md bg-background focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 data-checked:border-foreground data-checked:bg-foreground data-checked:text-background"
                  />
                </TableCell>
                <TableCell role="cell" className={numberCell}>
                  <button
                    type="button"
                    aria-current={selected || undefined}
                    aria-controls="invoice-verdict"
                    aria-label={`Review invoice ${row.invoiceNumber}`}
                    title={row.invoiceNumber}
                    className="block max-w-full cursor-pointer truncate rounded-sm font-mono text-xs max-md:text-muted-foreground"
                  >
                    {row.invoiceNumber}
                  </button>
                </TableCell>
                <TableCell role="cell" className="truncate max-md:p-0 max-md:font-medium">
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
                <TableCell role="cell" className="text-xs text-muted-foreground max-md:p-0 max-md:text-right">
                  {row.approvals}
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
