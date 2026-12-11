"""Read a curated SQLite snapshot and its recorded metadata for replay."""

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Literal, Self

from pydantic import AwareDatetime, BaseModel, Field
from starlette.concurrency import run_in_threadpool

from countersign.adapters.http.dto import InjectedText
from countersign.adapters.sqlite.payout_event_store import SqlitePayoutEventStore
from countersign.domain.payout import PayoutEvent

from .errors import ReplayMismatch
from .journal import stream_replay_events


class ReplaySnapshot(BaseModel):
    format: Literal[2]
    name: str = Field(min_length=1)
    recorded_at: AwareDatetime = Field(alias="recordedAt")
    network: Literal["testnet"]
    reflector: dict[str, list[dict]]
    annotations: dict[str, list[InjectedText]]

    @classmethod
    def load(cls, path: Path) -> Self:
        try:
            return cls.model_validate_json(path.read_bytes())
        except (OSError, ValueError) as error:
            raise ReplayMismatch(f"Invalid replay snapshot {path.name}: {error}") from None


class SnapshotEventJournal:
    def __init__(self, store: SqlitePayoutEventStore, speedup: float) -> None:
        self._store = store
        self._speedup = speedup

    async def stream(self, payout_id: str, snapshot: PayoutEvent) -> AsyncIterator[str]:
        history = await run_in_threadpool(self._store.history, payout_id)
        async for frame in stream_replay_events(payout_id, history, self._speedup):
            yield frame
