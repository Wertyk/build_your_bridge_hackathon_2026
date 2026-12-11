import { CircleCheck } from 'lucide-react'

export function PaidConfirmation({ fiat, holder, time, timeSource }: {
  fiat: string
  holder?: string | null
  time: string | null
  timeSource?: 'live' | 'replay'
}) {
  return (
    <section className="space-y-2 bg-background">
      <h2 className="flex items-center gap-2.5 font-heading text-[2.5rem] leading-none font-extrabold tracking-[-0.03em] [font-stretch:var(--display-stretch)]">
        <CircleCheck aria-hidden className="size-8 shrink-0 text-foreground" />
        Paid
      </h2>
      <p className="text-sm wrap-anywhere">
        Gaian reports {fiat} paid to {holder ? `the account held by ${holder}` : 'the account in this QR'}.
        {time && timeSource === 'live' && ` Countersign received this status at ${time}.`}
        {time && timeSource === 'replay' && ` The recorded Gaian status was last updated at ${time}.`}
      </p>
    </section>
  )
}
