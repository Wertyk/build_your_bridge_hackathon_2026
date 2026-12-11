"""Advance the front of a batch's persisted payout queue."""

from decimal import Decimal

from countersign.application.execute_payout import ExecutePayout
from countersign.application.ports import PayoutRepository
from countersign.domain.batch import Batch
from countersign.domain.payout import Payout, PayoutState, approval_ceiling, stops_polling


def latest_attempts(queue: list[Payout]) -> dict[int, Payout]:
    return {payout.position: payout for payout in queue}


def batch_attempt_ceiling(batch: Batch, latest: dict[int, Payout]) -> Decimal:
    return sum(
        (
            latest[position].approved_ceiling
            if position in latest
            else approval_ceiling(quote.usdc_amount)
            for position, quote in enumerate(batch.quotes, start=1)
        ),
        Decimal(0),
    )


class ExecuteBatch:
    def __init__(self, payouts: PayoutRepository, execute: ExecutePayout) -> None:
        self._payouts = payouts
        self._execute = execute

    def current(self, batch_id: str) -> Payout | None:
        # A hold and a pending refund both keep this row at the front of the queue.
        return next(
            (
                payout
                for payout in self._payouts.list_for_batch(batch_id)
                if payout.state != PayoutState.REMAINDER_RETURNED
            ),
            None,
        )

    def run(self, payout_id: str) -> Payout | None:
        """Advance the scheduled row or return the row the caller should schedule."""
        payout = self._payouts.get(payout_id)
        if payout is None:
            return None
        batch_id = payout.batch_id
        if batch_id is not None:
            payout = self.current(batch_id)
        if payout is None or payout.id != payout_id or stops_polling(payout.state):
            return payout

        updated = self._execute.run(payout_id)
        if batch_id is not None and updated.state == PayoutState.REMAINDER_RETURNED:
            return self.current(batch_id)
        return updated
