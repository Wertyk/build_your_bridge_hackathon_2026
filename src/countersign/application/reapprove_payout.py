"""Record a new payout approval against the quote that triggered the hold."""

from decimal import Decimal

from countersign.application.execute_batch import batch_attempt_ceiling, latest_attempts
from countersign.application.ports import BatchRepository, Clock, PayoutConflict, PayoutRepository
from countersign.domain.batch import DEFAULT_MAX_BATCH_USDC, Batch, check_batch_ceiling
from countersign.domain.payout import InvalidTransition, Payout, PayoutState


class ReapprovePayout:
    def __init__(
        self,
        payouts: PayoutRepository,
        batches: BatchRepository,
        clock: Clock,
        *,
        max_batch_usdc: Decimal = DEFAULT_MAX_BATCH_USDC,
    ) -> None:
        self._payouts = payouts
        self._batches = batches
        self._clock = clock
        self._max_batch_usdc = max_batch_usdc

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
            if decision.state == PayoutState.VAULT_FUNDED:
                self._check_ceiling(batch, decision)
            try:
                return self._payouts.save(decision)
            except PayoutConflict:
                payout = self._payouts.get(payout_id)
                if payout is None:
                    raise KeyError(payout_id) from None

    def _check_ceiling(self, batch: Batch, decision: Payout) -> None:
        if len(batch.invoice_ids) == 1:
            check_batch_ceiling(decision.approved_ceiling, self._max_batch_usdc)
            return

        # Only the queue head can reprice. The other attempts keep their saved ceilings.
        latest = latest_attempts(self._payouts.list_for_batch(batch.id))
        latest[decision.position] = decision
        check_batch_ceiling(batch_attempt_ceiling(batch, latest), self._max_batch_usdc)
