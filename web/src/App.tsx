import { PreviewPage } from "@/routes/preview/PreviewPage"

function App() {
  if (window.location.pathname.replace(/\/+$/, "").endsWith("/preview")) {
    return <PreviewPage />
  }
  return (
    <main className="min-h-svh p-8">
      <h1 className="text-2xl font-semibold">Countersign</h1>
    </main>
  )
}

export default App
