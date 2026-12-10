"""Apply one approval per authenticated operator."""

from countersign.application.ports import BatchRepository, Clock
from countersign.domain.batch import Batch, BatchNotFound


class ApproveBatch:
    def __init__(self, batches: BatchRepository, clock: Clock) -> None:
        self._batches = batches
        self._clock = clock

    def __call__(self, batch_id: str, operator: str) -> Batch:
        while True:
            batch = self._batches.get(batch_id)
            if batch is None:
                raise BatchNotFound("Batch not found")
            approved = batch.approve(operator, self._clock.now())
            if approved == batch or self._batches.update(batch, approved):
                return approved
