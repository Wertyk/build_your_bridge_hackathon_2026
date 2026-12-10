"""Persist event claims independently of payout snapshots."""

import sqlite3
from contextlib import closing
from pathlib import Path


class SQLiteProviderEventStore:
    def __init__(self, path: str | Path) -> None:
        self._path = path
        with closing(sqlite3.connect(path)) as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS provider_events (event_key TEXT NOT NULL PRIMARY KEY)"
            )

    def add_if_new(self, key: str) -> bool:
        with closing(sqlite3.connect(self._path)) as conn, conn:
            result = conn.execute(
                "INSERT INTO provider_events (event_key) VALUES (?) ON CONFLICT(event_key) DO NOTHING",
                (key,),
            )
            return result.rowcount == 1
