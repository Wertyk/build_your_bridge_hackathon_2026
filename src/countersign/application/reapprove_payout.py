"""Record a new payout approval against the quote that triggered the hold."""

from countersign.application.ports import BatchRepository, Clock, PayoutConflict, PayoutRepository
from countersign.domain.payout import InvalidTransition, Payout


class ReapprovePayout:
    def __init__(self, payouts: PayoutRepository, batches: BatchRepository, clock: Clock) -> None:
        self._payouts = payouts
        self._batches = batches
        self._clock = clock

    def __call__(self, payout_id: str, operator: str) -> Payout:
        payout = self._payouts.get(payout_id)
        if payout is None:
            raise KeyError(payout_id)
        batch = self._batches.get(payout.batch_id or payout.id)
        if batch is None or not batch.approved:
            raise InvalidTransition("An approved batch is required to reapprove a payout")

        review_round = payout.reapproval_round
        while True:
            if payout.reapproval_round != review_round:
                raise InvalidTransition("The payout now requires a decision on a different quote")
            decision = payout.reapprove(operator, self._clock.now(), batch.required_approvals)
            if decision == payout:
                return payout
            try:
                return self._payouts.save(decision)
            except PayoutConflict:
                payout = self._payouts.get(payout_id)
                if payout is None:
                    raise KeyError(payout_id) from None
