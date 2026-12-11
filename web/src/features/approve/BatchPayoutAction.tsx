import { StartPayoutButton, StartPayoutStatus } from './components/StartPayout'
import { useStartPayout } from './hooks/useStartPayout'

export function BatchPayoutAction({ batchId, multiple, refresh }: { batchId: string; multiple: boolean; refresh: () => void }) {
  const payout = useStartPayout(batchId, multiple, refresh)

  return (
    <div className="min-w-0 max-w-full space-y-2">
      <StartPayoutButton payout={payout} inTable />
      <StartPayoutStatus payout={payout} />
    </div>
  )
}
