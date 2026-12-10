"""Stream the events emitted by the replay payout at an accelerated pace."""

from asyncio import sleep
from collections.abc import AsyncIterator

from countersign.adapters.http.mapping import map_payout_event
from countersign.adapters.http.sse import END_EVENT
from countersign.domain.payout import PayoutEvent, PayoutState

from .errors import ReplayMismatch, require_equal
from .recording import PayoutEvidence, visible_events


class ReplayEventJournal:
    def __init__(self, evidence: PayoutEvidence, speedup: float) -> None:
        self._evidence = evidence
        self._speedup = speedup
        self._events: list[PayoutEvent] = []

    def publish(self, payout_id: str, event: PayoutEvent) -> None:
        require_equal("payout event ID", self._evidence.final.id, payout_id)
        index = len(self._events)
        if index >= len(self._evidence.events) or self._evidence.events[index] != event:
            raise ReplayMismatch(
                f"Replay differs from recorded payout event {index + 1}: {event.step}"
            )
        self._events.append(event)

    def check_complete(self) -> None:
        require_equal("payout event count", len(self._evidence.events), len(self._events))

    async def stream(self, payout_id: str, snapshot: PayoutEvent) -> AsyncIterator[str]:
        require_equal("SSE payout ID", self._evidence.final.id, payout_id)
        previous = None
        for event in visible_events(self._events):
            if previous is not None:
                seconds = (event.at - previous.at).total_seconds() / self._speedup
                await sleep(max(0.3, min(2.5, seconds)))
            guard = self._evidence.guard if event.step == PayoutState.XDR_VERIFIED else None
            yield f"data: {map_payout_event(payout_id, event, guard_result=guard).model_dump_json()}\n\n"
            previous = event
        yield END_EVENT
