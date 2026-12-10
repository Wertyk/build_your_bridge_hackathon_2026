import { InboxPage } from "@/routes/inbox/InboxPage"
import { InvoicePage } from "@/routes/invoice/InvoicePage"
import { PreviewPage } from "@/routes/preview/PreviewPage"

function App() {
  const path = window.location.pathname.replace(/\/+$/, "")
  if (path.endsWith("/preview")) {
    return <PreviewPage />
  }
  const invoice = /\/invoices\/([^/]+)$/.exec(path)
  if (invoice) {
    return <InvoicePage invoiceId={decodeURIComponent(invoice[1])} />
  }
  if (path === "/app") {
    return <InboxPage />
  }
  return (
    <main className="min-h-svh p-8">
      <h1 className="text-2xl font-semibold">Countersign</h1>
    </main>
  )
}

export default App
