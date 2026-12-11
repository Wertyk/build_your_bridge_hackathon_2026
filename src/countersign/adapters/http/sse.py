"""Replay or stream payout events published by the execution use case."""

import asyncio
from collections.abc import AsyncIterator
from datetime import datetime
from threading import Lock
from typing import Protocol

from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool

from countersign.application.execute_payout import payout_event_tx_hash
from countersign.domain.payout import Payout, PayoutEvent, stops_polling

from .mapping import map_payout_event

END_EVENT = "event: end\ndata: {}\n\n"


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


class PayoutEventStore(Protocol):
    """Durable history of a payout's events, in publication order."""

    def append(self, payout_id: str, event: PayoutEvent) -> None: ...

    def history(self, payout_id: str) -> list[PayoutEvent]: ...


class PayoutEventJournal:
    def __init__(self, *, keep_alive: float = 15, store: PayoutEventStore | None = None) -> None:
        self._keep_alive = keep_alive
        self._store = store
        self._publish_lock = Lock()
        self._lock = Lock()
        self._history: dict[str, list[PayoutEvent]] = {}
        self._subscribers: dict[str, dict[asyncio.Event, asyncio.AbstractEventLoop]] = {}

    def _load_history(self, payout_id: str) -> None:
        if self._store is None:
            return
        with self._lock:
            if payout_id in self._history:
                return
        history = self._store.history(payout_id)
        with self._lock:
            self._history.setdefault(payout_id, history)

    def publish(self, payout_id: str, event: PayoutEvent) -> None:
        # Serialize writes and their delivery without holding the subscriber lock during SQLite I/O.
        with self._publish_lock:
            if self._store is not None:
                self._load_history(payout_id)
                self._store.append(payout_id, event)
            with self._lock:
                self._history.setdefault(payout_id, []).append(event)
                for wake, loop in self._subscribers.get(payout_id, {}).items():
                    loop.call_soon_threadsafe(wake.set)

    async def stream(self, payout_id: str, snapshot: PayoutEvent) -> AsyncIterator[str]:
        if self._store is not None:
            await run_in_threadpool(self._load_history, payout_id)
        loop = asyncio.get_running_loop()
        wake = asyncio.Event()
        with self._lock:
            self._subscribers.setdefault(payout_id, {})[wake] = loop
            history = self._history.get(payout_id, [])
            replay = history.copy()
        offset = len(replay)

        try:
            if not replay:
                replay.append(snapshot)
            # The journal can advance between the route reading the payout and subscribing.
            elif replay[-1].at <= snapshot.at:
                last = replay[-1]
                if (last.step, last.stellar_status, last.gaian_status) != (
                    snapshot.step,
                    snapshot.stellar_status,
                    snapshot.gaian_status,
                ):
                    replay.append(snapshot)
            pending = replay
            while True:
                for event in pending:
                    yield f"data: {map_payout_event(payout_id, event).model_dump_json()}\n\n"

                # Events can arrive while a batch is being sent. End only at the journal tail.
                with self._lock:
                    wake.clear()
                    unread = self._history.get(payout_id, [])[offset:]
                if unread:
                    offset += len(unread)
                elif pending and stops_polling(pending[-1].step):
                    yield END_EVENT
                    return
                else:
                    try:
                        await asyncio.wait_for(wake.wait(), self._keep_alive)
                    except TimeoutError:
                        yield ": keep-alive\n\n"
                pending = unread
        finally:
            with self._lock:
                subscribers = self._subscribers[payout_id]
                del subscribers[wake]
                if not subscribers:
                    del self._subscribers[payout_id]
