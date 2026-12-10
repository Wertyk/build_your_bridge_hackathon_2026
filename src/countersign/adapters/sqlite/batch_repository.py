"""Persist batch approval snapshots and compare them atomically on updates."""

import sqlite3
from contextlib import closing
from pathlib import Path

from pydantic import TypeAdapter

from countersign.domain.batch import Batch

_BATCH = TypeAdapter(Batch)


class SQLiteBatchRepository:
    def __init__(self, path: Path) -> None:
        self._path = path
        with closing(sqlite3.connect(path)) as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS batches (id TEXT PRIMARY KEY, payload BLOB)")

    def get(self, batch_id: str) -> Batch | None:
        with closing(sqlite3.connect(self._path)) as conn:
            row = conn.execute("SELECT payload FROM batches WHERE id = ?", (batch_id,)).fetchone()
        return _BATCH.validate_json(row[0]) if row is not None else None

    def list(self) -> list[Batch]:
        with closing(sqlite3.connect(self._path)) as conn:
            rows = conn.execute("SELECT payload FROM batches ORDER BY rowid DESC").fetchall()
        return [_BATCH.validate_json(payload) for (payload,) in rows]

    def add(self, batch: Batch) -> bool:
        with closing(sqlite3.connect(self._path)) as conn, conn:
            result = conn.execute(
                "INSERT INTO batches VALUES (?, ?) ON CONFLICT(id) DO NOTHING",
                (batch.id, _BATCH.dump_json(batch)),
            )
            return result.rowcount == 1

    def update(self, previous: Batch, batch: Batch) -> bool:
        # Compare decoded snapshots, then swap on the stored bytes: snapshots written
        # before a field was added decode equal but serialize differently.
        with closing(sqlite3.connect(self._path)) as conn, conn:
            row = conn.execute("SELECT payload FROM batches WHERE id = ?", (batch.id,)).fetchone()
            if row is None or _BATCH.validate_json(row[0]) != previous:
                return False
            result = conn.execute(
                "UPDATE batches SET payload = ? WHERE id = ? AND payload = ?",
                (_BATCH.dump_json(batch), batch.id, row[0]),
            )
            return result.rowcount == 1
