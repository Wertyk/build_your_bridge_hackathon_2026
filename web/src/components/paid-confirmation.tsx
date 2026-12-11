import { CircleCheck } from 'lucide-react'

export function PaidConfirmation({ fiat, supplier, time }: { fiat: string; supplier: string; time: string | null }) {
  return (
    <section className="space-y-2 bg-background">
      <h2 className="flex items-center gap-2.5 font-heading text-[2.5rem] leading-none font-extrabold tracking-[-0.03em] [font-stretch:var(--display-stretch)]">
        <CircleCheck aria-hidden className="size-8 shrink-0 text-foreground" />
        Paid
      </h2>
      <p className="text-sm">Gaian reports {fiat} paid to {supplier}&apos;s account{time && ` at ${time}`}.</p>
    </section>
  )
}
