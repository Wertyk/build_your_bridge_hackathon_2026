"""Replay or stream payout events published by the execution use case."""

import asyncio
from collections import defaultdict
from collections.abc import AsyncIterator
from datetime import datetime
from threading import Lock

from fastapi.responses import StreamingResponse

from countersign.application.execute_payout import payout_event_tx_hash
from countersign.domain.payout import Payout, PayoutEvent, PayoutState

from .mapping import map_payout_event

END_EVENT = "event: end\ndata: {}\n\n"


def stops_polling(step: PayoutState) -> bool:
    # Completed, failed and expired payouts can still need to return vault funds.
    return step in {PayoutState.REMAINDER_RETURNED, PayoutState.NEEDS_REAPPROVAL}


def current_event(payout: Payout, at: datetime) -> PayoutEvent:
    return PayoutEvent(
        step=payout.state,
        stellar_status=payout.stellar_status,
        gaian_status=payout.gaian_status,
        tx_hash=payout_event_tx_hash(payout, payout.state),
        order_id=payout.order.id if payout.order else None,
        at=at,
        failure_reason=payout.failure_reason,
    )


class PayoutStreamResponse(StreamingResponse):
    media_type = "text/event-stream"


class PayoutEventJournal:
    def __init__(self, *, keep_alive: float = 15) -> None:
        self._keep_alive = keep_alive
        self._lock = Lock()
        self._history: dict[str, list[PayoutEvent]] = defaultdict(list)
        self._subscribers: dict[str, dict[asyncio.Event, asyncio.AbstractEventLoop]] = {}

    def publish(self, payout_id: str, event: PayoutEvent) -> None:
        with self._lock:
            self._history[payout_id].append(event)
            for wake, loop in self._subscribers.get(payout_id, {}).items():
                loop.call_soon_threadsafe(wake.set)

    async def stream(self, payout_id: str, snapshot: PayoutEvent) -> AsyncIterator[str]:
        loop = asyncio.get_running_loop()
        wake = asyncio.Event()
        with self._lock:
            self._subscribers.setdefault(payout_id, {})[wake] = loop
            history = self._history.get(payout_id, [])
            replay = history.copy()
        offset = len(replay)

        try:
            pending = replay or [snapshot]
            while True:
                for event in pending:
                    yield f"data: {map_payout_event(payout_id, event).model_dump_json()}\n\n"
                    if stops_polling(event.step):
                        yield END_EVENT
                        return

                with self._lock:
                    wake.clear()
                    pending = self._history.get(payout_id, [])[offset:]
                    offset += len(pending)
                if not pending:
                    try:
                        await asyncio.wait_for(wake.wait(), self._keep_alive)
                    except TimeoutError:
                        yield ": keep-alive\n\n"
        finally:
            with self._lock:
                subscribers = self._subscribers[payout_id]
                del subscribers[wake]
                if not subscribers:
                    del self._subscribers[payout_id]
