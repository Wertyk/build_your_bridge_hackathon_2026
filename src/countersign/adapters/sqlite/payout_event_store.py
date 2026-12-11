"""Persist payout events in publication order."""

import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

from countersign.domain.payout import GaianStatus, PayoutEvent, PayoutState, StellarStatus

_SCHEMA = """
CREATE TABLE IF NOT EXISTS payout_events (
    payout_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    step TEXT NOT NULL,
    stellar_status TEXT NOT NULL,
    gaian_status TEXT NOT NULL,
    tx_hash TEXT,
    order_id TEXT,
    at TEXT NOT NULL,
    failure_reason TEXT,
    PRIMARY KEY (payout_id, seq)
)
"""


class SqlitePayoutEventStore:
    def __init__(self, path: str | Path) -> None:
        self._path = path
        with closing(sqlite3.connect(self._path)) as conn:
            conn.execute(_SCHEMA)

    def append(self, payout_id: str, event: PayoutEvent) -> None:
        with closing(sqlite3.connect(self._path)) as conn, conn:
            conn.execute(
                """
                INSERT INTO payout_events (
                    payout_id, seq, step, stellar_status, gaian_status,
                    tx_hash, order_id, at, failure_reason
                )
                SELECT ?, COALESCE(MAX(seq), 0) + 1, ?, ?, ?, ?, ?, ?, ?
                FROM payout_events WHERE payout_id = ?
                """,
                (
                    payout_id,
                    event.step.value,
                    event.stellar_status.value,
                    event.gaian_status.value,
                    event.tx_hash,
                    event.order_id,
                    event.at.isoformat(),
                    event.failure_reason,
                    payout_id,
                ),
            )

    def history(self, payout_id: str) -> list[PayoutEvent]:
        with closing(sqlite3.connect(self._path)) as conn:
            rows = conn.execute(
                """
                SELECT step, stellar_status, gaian_status, tx_hash, order_id, at, failure_reason
                FROM payout_events WHERE payout_id = ? ORDER BY seq
                """,
                (payout_id,),
            ).fetchall()
        return [
            PayoutEvent(
                step=PayoutState(step),
                stellar_status=StellarStatus(stellar_status),
                gaian_status=GaianStatus(gaian_status),
                tx_hash=tx_hash,
                order_id=order_id,
                at=datetime.fromisoformat(at),
                failure_reason=failure_reason,
            )
            for step, stellar_status, gaian_status, tx_hash, order_id, at, failure_reason in rows
        ]
