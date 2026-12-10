import { AppModeProvider } from "@/features/demo/AppModeProvider"
import { BatchesPage } from "@/routes/batches/BatchesPage"
import { InboxPage } from "@/routes/inbox/InboxPage"
import { InvoicePage } from "@/routes/invoice/InvoicePage"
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
  if (path === "/app/passports") return <BatchesPage paidOnly />

  const passport = /^\/app\/passports\/([^/]+)$/.exec(path)
  if (passport) {
    const payoutId = decodeURIComponent(passport[1])
    return <PassportPage key={payoutId} payoutId={payoutId} />
  }
  return null
}

function App() {
  const path = window.location.pathname.replace(/\/+$/, "")
  if (path.endsWith("/preview")) return <PreviewPage />

  const page = appPage(path)
  if (page) return <AppModeProvider>{page}</AppModeProvider>

  return (
    <main className="min-h-svh p-8">
      <h1 className="text-2xl font-semibold">Countersign</h1>
    </main>
  )
}

export default App
