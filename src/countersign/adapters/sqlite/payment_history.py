"""Read the payment history used by both invoice and standalone payout intake."""

import sqlite3

from countersign.application.read_payouts import PAYOUT_HISTORY_PREFIX
from countersign.domain.qr import QrError, parse_qr
from countersign.domain.vop.engine import SeenInvoice, payment_keys

# Keep payment intents reserved unless the failed attempt cannot have paid Gaian.
ACTIVE_INTENT = """NOT (
    COALESCE(json_extract(payload, '$.outcome'), '') IN ('failed', 'expired', 'cancelled')
    AND (
        json_extract(payload, '$.payment') IS NULL
        OR COALESCE(json_extract(payload, '$.stellar_status'), '') IN ('failed', 'expired')
    )
)"""


def table_exists(conn: sqlite3.Connection, table: str) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
        ).fetchone()
        is not None
    )


def seen_payment_keys(conn: sqlite3.Connection) -> tuple[SeenInvoice, ...]:
    invoices_exist = table_exists(conn, "invoices")
    history = []
    if invoices_exist:
        rows = conn.execute(
            """SELECT id, verified_hash, json_extract(CAST(payload AS TEXT), '$.qr') FROM invoices
               WHERE verified_hash IS NOT NULL ORDER BY rowid"""
        )
        history.extend(
            SeenInvoice(invoice_id, invoice_hash, payment_keys(parse_qr(qr)))
            for invoice_id, invoice_hash, qr in rows
        )

    if table_exists(conn, "payouts"):
        # A single-invoice payout may use the invoice ID with no explicit batch_id.
        unlinked = (
            "NOT EXISTS (SELECT 1 FROM invoices WHERE invoices.id = payouts.id)"
            if invoices_exist
            else "1"
        )
        payouts = conn.execute(
            f"""SELECT id, json_extract(CAST(payload AS TEXT), '$.qr') FROM payouts
               WHERE json_extract(CAST(payload AS TEXT), '$.batch_id') IS NULL
                 AND {unlinked}
                 AND {ACTIVE_INTENT}
               ORDER BY rowid"""
        )
        for payout_id, qr in payouts:
            try:
                keys = payment_keys(parse_qr(qr))
            except QrError:
                # The payout repository also accepts snapshots without a parseable QR.
                keys = None
            history.append(SeenInvoice(f"{PAYOUT_HISTORY_PREFIX}{payout_id}", "", keys))
    return tuple(history)
