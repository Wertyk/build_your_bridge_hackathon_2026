import { useSyncExternalStore } from "react"

import { AppModeProvider } from "@/features/demo/AppModeProvider"
import { OperatorProvider } from "@/features/operator/OperatorProvider"
import { BatchesPage } from "@/routes/batches/BatchesPage"
import { InboxPage } from "@/routes/inbox/InboxPage"
import { InvoicePage } from "@/routes/invoice/InvoicePage"
import { PassportsPage } from '@/routes/passport/PassportsPage'
import { PassportPage } from "@/routes/passport/PassportPage"
import { PayoutPage } from "@/routes/payout/PayoutPage"
import { PreviewPage } from "@/routes/preview/PreviewPage"

function appPage(path: string) {
  const invoice = /\/invoices\/([^/]+)$/.exec(path)
  if (invoice) {
    return <InvoicePage invoiceId={decodeURIComponent(invoice[1])} />
  }
  const payout = /^\/app\/payouts\/([^/]+)$/.exec(path)
  if (payout) {
    const payoutId = decodeURIComponent(payout[1])
    return <PayoutPage key={payoutId} payoutId={payoutId} />
  }
  if (path === "/app") {
    return <InboxPage />
  }
  if (path === "/app/batches") return <BatchesPage />
  if (path === "/app/passports") return <PassportsPage />

  const passport = /^\/app\/passports\/([^/]+)$/.exec(path)
  if (passport) {
    const payoutId = decodeURIComponent(passport[1])
    return <PassportPage key={payoutId} payoutId={payoutId} />
  }
  return null
}

function subscribePath(onChange: () => void) {
  window.addEventListener("popstate", onChange)
  return () => window.removeEventListener("popstate", onChange)
}

function readPath() {
  return window.location.pathname.replace(/\/+$/, "")
}

function App() {
  const path = useSyncExternalStore(subscribePath, readPath)
  if (path.endsWith("/preview")) return <PreviewPage />

  const page = appPage(path)
  if (page) return <AppModeProvider><OperatorProvider>{page}</OperatorProvider></AppModeProvider>

  return (
    <main className="min-h-svh p-8">
      <h1 className="text-2xl font-semibold">Countersign</h1>
    </main>
  )
}

export default App
