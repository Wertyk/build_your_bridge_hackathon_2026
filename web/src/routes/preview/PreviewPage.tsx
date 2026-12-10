import type { CSSProperties, ReactNode } from "react"
import {
  CircleCheck,
  CircleDot,
  CircleX,
  Copy,
  FileText,
  Inbox,
  Layers,
  ShieldAlert,
  UserPlus,
  type LucideIcon,
} from "lucide-react"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"

import {
  blockedRow,
  registeredAccount,
  sampleRows,
  type DiffSegment,
  type Outcome,
  type SampleRow,
} from "./sample"

type ThemeId = "a" | "b" | "c"

const outcomeMeta: Record<Outcome, { label: string; icon: LucideIcon; tone: string }> = {
  MATCH: { label: "Match", icon: CircleCheck, tone: "var(--success)" },
  CLOSE: { label: "Close match", icon: CircleDot, tone: "var(--warning)" },
  NO_MATCH: { label: "No match", icon: CircleX, tone: "var(--danger)" },
  NEW_PAYEE: { label: "New payee", icon: UserPlus, tone: "var(--info)" },
  DETAILS_CHANGED: { label: "Details changed", icon: ShieldAlert, tone: "var(--danger)" },
  DUPLICATE_INVOICE: { label: "Duplicate", icon: Copy, tone: "var(--danger)" },
}

const display: CSSProperties = { fontFamily: "var(--font-heading)" }
const code: CSSProperties = { fontFamily: "var(--font-mono)" }

function money(row: Pick<SampleRow, "currency" | "amount">) {
  const value = new Intl.NumberFormat("en-US", {
    minimumFractionDigits: row.currency === "VND" ? 0 : 2,
    maximumFractionDigits: row.currency === "VND" ? 0 : 2,
  }).format(row.amount)
  return `${value} ${row.currency}`
}

/** DESIGN.md: character-level marks only for close names (similarity >= 80); unrelated names are marked whole. */
function wholeOrDiff(row: SampleRow, side: "invoice" | "bank"): DiffSegment[] {
  if (row.similarity !== null && row.similarity >= 80) {
    return row.nameDiff[side]
  }
  const text = row.nameDiff[side].map((segment) => segment.text).join("")
  return [{ kind: "replace", text }]
}

function masked(account: string) {
  return `•••• ${account.slice(-4)}`
}

function OutcomeBadge({ outcome }: { outcome: Outcome }) {
  const meta = outcomeMeta[outcome]
  const Icon = meta.icon
  return (
    <span
      className="inline-flex h-6 items-center gap-1.5 rounded-[var(--radius)] border px-2 text-xs font-medium whitespace-nowrap"
      style={{
        color: meta.tone,
        borderColor: `color-mix(in oklab, ${meta.tone} 35%, transparent)`,
        background: `color-mix(in oklab, ${meta.tone} 9%, transparent)`,
      }}
    >
      <Icon className="size-3.5" aria-hidden />
      {meta.label}
    </span>
  )
}

function DiffText({ segments, emphasis }: { segments: DiffSegment[]; emphasis: string }) {
  return (
    <>
      {segments.map((segment, index) =>
        segment.kind === "equal" ? (
          <span key={index}>{segment.text}</span>
        ) : (
          <mark
            key={index}
            className="rounded-[2px] px-[1px] text-inherit underline decoration-2 underline-offset-4"
            style={{
              background: `color-mix(in oklab, ${emphasis} 16%, transparent)`,
              textDecorationColor: emphasis,
            }}
          >
            {segment.text}
          </mark>
        ),
      )}
    </>
  )
}

function Shell({ theme }: { theme: ThemeId }) {
  const items: Array<[LucideIcon, string, boolean]> = [
    [Inbox, "Inbox", true],
    [Layers, "Batches", false],
    [FileText, "Passports", false],
  ]
  return (
    <div
      className="flex items-center justify-between px-4 py-2.5"
      style={{ background: "var(--shell)", color: "var(--shell-foreground)" }}
    >
      <span className="text-sm font-semibold tracking-[-0.01em]" style={display}>
        Countersign
      </span>
      <nav aria-label={`Direction ${theme.toUpperCase()} navigation`} className="flex gap-1 text-xs">
        {items.map(([Icon, label, current]) => (
          <span
            key={label}
            aria-current={current ? "page" : undefined}
            className="inline-flex items-center gap-1.5 rounded-[var(--radius)] px-2 py-1"
            style={
              current
                ? { background: "var(--primary)", color: "var(--primary-foreground)" }
                : { opacity: 0.8 }
            }
          >
            <Icon className="size-3.5" aria-hidden />
            {label}
          </span>
        ))}
      </nav>
    </div>
  )
}

function Palette() {
  const swatches: Array<[string, string]> = [
    ["Ground", "var(--background)"],
    ["Ink", "var(--foreground)"],
    ["Primary", "var(--primary)"],
    ["Shell", "var(--shell)"],
    ["Success", "var(--success)"],
    ["Warning", "var(--warning)"],
    ["Danger", "var(--danger)"],
    ["Info", "var(--info)"],
  ]
  return (
    <ul className="grid grid-cols-4 gap-x-3 gap-y-2" aria-label="Palette">
      {swatches.map(([name, value]) => (
        <li key={name} className="flex items-center gap-2 text-xs">
          <span
            className="size-5 shrink-0 rounded-[var(--radius)] border"
            style={{ background: value, borderColor: "color-mix(in oklab, var(--foreground) 18%, transparent)" }}
            aria-hidden
          />
          {name}
        </li>
      ))}
    </ul>
  )
}

function TypeScale() {
  return (
    <div className="space-y-1.5">
      <p
        className="text-[2rem] leading-none font-bold tracking-[-0.02em]"
        style={{ ...display, fontStretch: "var(--display-stretch, 100%)" }}
      >
        Blocked
      </p>
      <p className="text-xl font-semibold tracking-[-0.01em]" style={display}>
        Supplier payouts this week
      </p>
      <p className="max-w-[60ch] text-sm leading-relaxed">
        The bank reports who owns the account behind each QR code, so a swapped invoice stops before money moves.
      </p>
      <p className="text-xs" style={{ color: "var(--muted-foreground)" }}>
        Updated from Gaian parseQr · registry of 3 suppliers
      </p>
      <p className="text-xs" style={code}>
        tx 11a5d941…dd50 · memo 3f9a2c5b7d1e
      </p>
    </div>
  )
}

function Controls({ theme }: { theme: ThemeId }) {
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-2">
        <Button>Approve batch</Button>
        <Button variant="outline">Ask second approver</Button>
        <Button variant="ghost">Reject</Button>
      </div>
      <div className="grid max-w-xs gap-1.5">
        <Label htmlFor={`supplier-${theme}`}>Supplier name</Label>
        <Input id={`supplier-${theme}`} defaultValue="Saigon Roasters Co., Ltd" />
      </div>
      <div className="flex flex-wrap gap-1.5">
        {(Object.keys(outcomeMeta) as Outcome[]).map((outcome) => (
          <OutcomeBadge key={outcome} outcome={outcome} />
        ))}
      </div>
    </div>
  )
}

function InvoiceTable() {
  return (
    <Table className="text-[13px]">
      <TableHeader>
        <TableRow>
          <TableHead>Invoice</TableHead>
          <TableHead>Supplier</TableHead>
          <TableHead className="text-right">Amount</TableHead>
          <TableHead>Check</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {sampleRows.map((row) => (
          <TableRow key={row.invoice} className="h-[var(--row-h)]">
            <TableCell style={code} className="text-xs">
              {row.invoice.replace("INV-2026-", "#")}
            </TableCell>
            <TableCell className="max-w-[7rem] truncate">{row.invoiceName}</TableCell>
            <TableCell className="text-right">{money(row)}</TableCell>
            <TableCell>
              <OutcomeBadge outcome={row.outcome} />
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}

function Facts() {
  const rows: Array<[string, ReactNode]> = [
    ["Registered account", `${registeredAccount.bankBin} ${masked(registeredAccount.account)}`],
    ["Account in this QR", `${blockedRow.bankBin} ${masked(blockedRow.account)}`],
    ["Amount", money(blockedRow)],
  ]
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-xs">
      {rows.map(([term, value]) => (
        <div key={term} className="contents">
          <dt style={{ color: "var(--muted-foreground)" }}>{term}</dt>
          <dd className="text-right">{value}</dd>
        </div>
      ))}
    </dl>
  )
}

function SignatureA() {
  return (
    <div className="-mx-4 border-t">
      <div className="px-4 py-3" style={{ background: "var(--danger)", color: "#ffffff" }}>
        <p
          className="text-[2.5rem] leading-none font-extrabold tracking-[-0.03em]"
          style={{ ...display, fontStretch: "var(--display-stretch, 100%)" }}
        >
          Blocked
        </p>
        <p className="mt-1 text-sm">The bank says this account belongs to {blockedRow.bankName}.</p>
      </div>
      <div className="space-y-3 px-4 py-3">
        <div className="space-y-1">
          <p className="text-xs" style={{ color: "var(--muted-foreground)" }}>
            On the invoice
          </p>
          <p className="text-xl font-semibold tracking-[-0.01em]" style={display}>
            <DiffText segments={wholeOrDiff(blockedRow, "invoice")} emphasis="var(--danger)" />
          </p>
          <p className="text-xs" style={{ color: "var(--muted-foreground)" }}>
            At the bank
          </p>
          <p className="text-xl font-semibold tracking-[-0.01em]" style={display}>
            <DiffText segments={wholeOrDiff(blockedRow, "bank")} emphasis="var(--danger)" />
          </p>
        </div>
        <Facts />
      </div>
    </div>
  )
}



export function PreviewPage() {
  return (
    <main className="min-h-svh bg-muted px-4 py-6 md:px-6">
      <header className="mx-auto mb-6 max-w-[40rem] space-y-1">
        <h1 className="text-2xl font-bold tracking-[-0.02em]" style={{ fontStretch: "var(--headline-stretch)" }}>
          Countersign style sample
        </h1>
        <p className="max-w-[58ch] text-sm text-muted-foreground">
          The living reference for countersign/DESIGN.md (direction A · Identity manual). Synthetic demo registry:
          every supplier, account and amount is fictional; each check result was computed by Countersign&apos;s
          verification engine.
        </p>
      </header>
      <section
        className="mx-auto max-w-[40rem] overflow-hidden rounded-[var(--radius)] border bg-background"
        aria-labelledby="direction-a"
      >
        <Shell theme="a" />
        <div className="space-y-6 p-4">
          <div className="space-y-1">
            <h2 id="direction-a" className="text-lg font-semibold">
              Identity manual
            </h2>
            <p className="text-sm">
              A corporate identity program: strict grid, black rail, one signal yellow for the action.
            </p>
          </div>
          <Palette />
          <TypeScale />
          <Controls theme="a" />
          <InvoiceTable />
          <SignatureA />
        </div>
      </section>
    </main>
  )
}
