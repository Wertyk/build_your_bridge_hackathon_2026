import { StartPayoutButton, StartPayoutStatus } from './components/StartPayout'
import { useStartPayout } from './hooks/useStartPayout'

export function BatchPayoutAction({ batchId }: { batchId: string }) {
  const payout = useStartPayout(batchId)

  return (
    <div className="min-w-0 max-w-full space-y-2">
      <StartPayoutButton payout={payout} inTable />
      <StartPayoutStatus payout={payout} />
    </div>
  )
}
