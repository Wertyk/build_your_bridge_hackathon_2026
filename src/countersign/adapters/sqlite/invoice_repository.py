"""Store the invoice and its VoP evidence in SQLite."""

import sqlite3
from contextlib import closing
from pathlib import Path

from pydantic import TypeAdapter

from countersign.domain.batch import InvoiceRecord
from countersign.domain.vop import VopOutcome

_INVOICE = TypeAdapter(InvoiceRecord)


class SQLiteInvoiceRepository:
    def __init__(self, path: Path) -> None:
        self._path = path
        with closing(sqlite3.connect(path)) as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS invoices (
                    id TEXT PRIMARY KEY,
                    verified_hash TEXT,
                    payload TEXT NOT NULL
                );
                CREATE UNIQUE INDEX IF NOT EXISTS invoices_verified_hash ON invoices(verified_hash);
                """
            )

    def get(self, invoice_id: str) -> InvoiceRecord | None:
        with closing(sqlite3.connect(self._path)) as conn:
            row = conn.execute(
                "SELECT payload FROM invoices WHERE id = ?", (invoice_id,)
            ).fetchone()
        return _INVOICE.validate_json(row[0]) if row is not None else None

    def list(self) -> list[InvoiceRecord]:
        with closing(sqlite3.connect(self._path)) as conn:
            rows = conn.execute("SELECT payload FROM invoices ORDER BY rowid DESC").fetchall()
        return [_INVOICE.validate_json(row[0]) for row in rows]

    def seen_hashes(self) -> set[str]:
        with closing(sqlite3.connect(self._path)) as conn:
            rows = conn.execute(
                "SELECT verified_hash FROM invoices WHERE verified_hash IS NOT NULL"
            ).fetchall()
        return {row[0] for row in rows}

    def add(self, invoice: InvoiceRecord) -> bool:
        original = invoice.supplier_name and invoice.vop.outcome != VopOutcome.DUPLICATE_INVOICE
        with closing(sqlite3.connect(self._path)) as conn, conn:
            result = conn.execute(
                "INSERT INTO invoices VALUES (?, ?, ?) ON CONFLICT(verified_hash) DO NOTHING",
                (
                    invoice.id,
                    invoice.invoice_hash if original else None,
                    _INVOICE.dump_json(invoice),
                ),
            )
            return result.rowcount == 1
