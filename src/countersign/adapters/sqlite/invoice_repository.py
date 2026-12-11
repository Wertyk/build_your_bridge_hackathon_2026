"""Store the invoice and its VoP evidence in SQLite."""

import sqlite3
from contextlib import closing
from dataclasses import replace
from pathlib import Path

from pydantic import TypeAdapter

from countersign.domain.batch import InvoiceRecord
from countersign.domain.qr import QrError, parse_qr
from countersign.domain.vop import VopOutcome
from countersign.domain.vop.engine import SeenInvoice, check_invoice_duplicates, payment_keys

_INVOICE = TypeAdapter(InvoiceRecord)
_PAYOUT_PREFIX = "payout:"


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

    @staticmethod
    def _seen_keys(conn: sqlite3.Connection) -> tuple[SeenInvoice, ...]:
        rows = conn.execute(
            """SELECT id, verified_hash, json_extract(CAST(payload AS TEXT), '$.qr') FROM invoices
               WHERE verified_hash IS NOT NULL ORDER BY rowid"""
        )
        history = [
            SeenInvoice(invoice_id, invoice_hash, payment_keys(parse_qr(qr)))
            for invoice_id, invoice_hash, qr in rows
        ]
        payout_table = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'payouts'"
        ).fetchone()
        if payout_table is None:
            return tuple(history)

        # A single-invoice payout may use the invoice ID with no explicit batch_id.
        payouts = conn.execute(
            """SELECT id, json_extract(CAST(payload AS TEXT), '$.qr') FROM payouts
               WHERE json_extract(CAST(payload AS TEXT), '$.batch_id') IS NULL
                 AND NOT EXISTS (SELECT 1 FROM invoices WHERE invoices.id = payouts.id)
               ORDER BY rowid"""
        )
        for payout_id, qr in payouts:
            try:
                keys = payment_keys(parse_qr(qr))
            except QrError:
                # The payout repository also accepts snapshots without a parseable QR.
                keys = None
            history.append(SeenInvoice(f"{_PAYOUT_PREFIX}{payout_id}", "", keys))
        return tuple(history)

    def seen_keys(self) -> tuple[SeenInvoice, ...]:
        with closing(sqlite3.connect(self._path)) as conn:
            # Keep invoice and payout history on the same read snapshot.
            conn.execute("BEGIN")
            return self._seen_keys(conn)

    @staticmethod
    def _insert(conn: sqlite3.Connection, invoice: InvoiceRecord) -> bool:
        original = invoice.supplier_name and invoice.vop.outcome != VopOutcome.DUPLICATE_INVOICE
        result = conn.execute(
            "INSERT INTO invoices VALUES (?, ?, ?) ON CONFLICT(verified_hash) DO NOTHING",
            (
                invoice.id,
                invoice.invoice_hash if original else None,
                _INVOICE.dump_json(invoice),
            ),
        )
        return result.rowcount == 1

    def add(self, invoice: InvoiceRecord) -> bool:
        with closing(sqlite3.connect(self._path)) as conn, conn:
            return self._insert(conn, invoice)

    def add_checked(self, invoice: InvoiceRecord) -> InvoiceRecord:
        with closing(sqlite3.connect(self._path)) as conn, conn:
            # A second upload may have verified its QR before this one reached SQLite.
            conn.execute("BEGIN IMMEDIATE")
            if invoice.supplier_name and invoice.vop.outcome != VopOutcome.DUPLICATE_INVOICE:
                vop = check_invoice_duplicates(
                    invoice.vop,
                    invoice_hash=invoice.invoice_hash,
                    keys=payment_keys(parse_qr(invoice.qr)),
                    seen_invoices=self._seen_keys(conn),
                )
                warning = vop.duplicate_warning
                if warning is not None and warning.invoice_id.startswith(_PAYOUT_PREFIX):
                    payout_id = warning.invoice_id.removeprefix(_PAYOUT_PREFIX)
                    warning = replace(
                        warning,
                        reason=f"Same bank account and amount as earlier payout {payout_id}",
                    )
                    vop = replace(vop, duplicate_warning=warning)
                invoice = replace(invoice, vop=vop)
            if not self._insert(conn, invoice):
                raise sqlite3.IntegrityError(
                    "Verified invoice hash conflicts after duplicate check"
                )
        return invoice
