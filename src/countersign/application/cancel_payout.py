"""Accept a cancellation and let execution confirm the vault refund."""

from countersign.application.ports import Clock, PayoutConflict, PayoutRepository
from countersign.domain.payout import Payout


class CancelPayout:
    def __init__(self, payouts: PayoutRepository, clock: Clock) -> None:
        self._payouts = payouts
        self._clock = clock

    def __call__(self, payout_id: str, operator: str, round: int, quote_id: str) -> Payout:
        while True:
            payout = self._payouts.get(payout_id)
            if payout is None:
                raise KeyError(payout_id)
            payout.require_decision_quote(round, quote_id)
            try:
                return self._payouts.save(payout.cancel(operator, self._clock.now()))
            except PayoutConflict:
                continue
