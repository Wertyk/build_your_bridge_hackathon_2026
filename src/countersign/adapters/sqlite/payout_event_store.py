"""Persist payout events in publication order."""

import json
import sqlite3
from contextlib import closing
from dataclasses import asdict
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from countersign.domain.payout import GaianStatus, PayoutEvent, PayoutState, StellarStatus
from countersign.domain.xdr_guard import Check, GuardResult, TimeBounds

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
    guard_result TEXT,
    PRIMARY KEY (payout_id, seq)
)
"""


def _encode_guard_value(value: object) -> dict[str, object]:
    if isinstance(value, Decimal):
        return {"decimal": str(value)}
    if isinstance(value, TimeBounds):
        return {"timebounds": asdict(value)}
    raise TypeError(f"Cannot persist XDR check value of type {type(value).__name__}")


def _decode_guard_value(value: object) -> object:
    if isinstance(value, dict):
        if "decimal" in value:
            return Decimal(value["decimal"])
        return TimeBounds(**value["timebounds"])
    return tuple(value) if isinstance(value, list) else value


def _encode_guard_result(result: GuardResult | None) -> str | None:
    if result is None:
        return None
    return json.dumps(
        [
            {"name": check.name, "ok": check.ok, "expected": check.expected, "actual": check.actual}
            for check in result.checks
        ],
        default=_encode_guard_value,
    )


def _decode_guard_result(payload: str | None) -> GuardResult | None:
    if payload is None:
        return None
    return GuardResult(
        tuple(
            Check(
                row["name"],
                row["ok"],
                _decode_guard_value(row["expected"]),
                _decode_guard_value(row["actual"]),
            )
            for row in json.loads(payload)
        )
    )


class SqlitePayoutEventStore:
    def __init__(self, path: str | Path) -> None:
        self._path = path
        with closing(sqlite3.connect(self._path)) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(_SCHEMA)
            if "guard_result" not in {
                row[1] for row in conn.execute("PRAGMA table_info(payout_events)")
            }:
                conn.execute("ALTER TABLE payout_events ADD COLUMN guard_result TEXT")

    def append(self, payout_id: str, event: PayoutEvent) -> None:
        with closing(sqlite3.connect(self._path)) as conn, conn:
            conn.execute(
                """
                INSERT INTO payout_events (
                    payout_id, seq, step, stellar_status, gaian_status,
                    tx_hash, order_id, at, failure_reason, guard_result
                )
                SELECT ?, COALESCE(MAX(seq), 0) + 1, ?, ?, ?, ?, ?, ?, ?, ?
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
                    _encode_guard_result(event.guard_result),
                    payout_id,
                ),
            )

    def history(self, payout_id: str) -> list[PayoutEvent]:
        with closing(sqlite3.connect(self._path)) as conn:
            rows = conn.execute(
                """
                SELECT step, stellar_status, gaian_status, tx_hash, order_id, at, failure_reason, guard_result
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
                guard_result=_decode_guard_result(guard_result),
            )
            for step, stellar_status, gaian_status, tx_hash, order_id, at, failure_reason, guard_result in rows
        ]
