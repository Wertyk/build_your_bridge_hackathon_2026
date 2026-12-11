"""Export selected live invoices and their payment evidence for offline replay."""

import argparse
import json
import sqlite3
from collections.abc import Sequence
from contextlib import closing
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from countersign.adapters.replay.fx import recorded_fx_results
from countersign.adapters.sqlite.batch_repository import SQLiteBatchRepository
from countersign.adapters.sqlite.invoice_repository import SQLiteInvoiceRepository
from countersign.adapters.sqlite.payout_event_store import SqlitePayoutEventStore
from countersign.adapters.sqlite.payout_repository import SQLitePayoutRepository

PROJECT = Path(__file__).resolve().parents[1]


def _copy_rows(source: Path, target: Path, invoice_numbers: set[str]) -> datetime:
    SQLiteInvoiceRepository(target)
    SQLiteBatchRepository(target)
    SQLitePayoutRepository(target)
    SqlitePayoutEventStore(target)

    with closing(sqlite3.connect(target, uri=True)) as conn, conn:
        conn.execute("ATTACH DATABASE ? AS live", (source.resolve().as_uri() + "?mode=ro",))
        conn.execute("BEGIN")
        # Preserve insertion order for repository lists and payout attempts within a batch.
        conn.execute(
            """
            INSERT INTO invoices (id, verified_hash, payload)
            SELECT id, verified_hash, payload FROM live.invoices
            WHERE json_extract(CAST(payload AS TEXT), '$.invoice_number')
                IN (SELECT value FROM json_each(?))
            ORDER BY rowid
            """,
            (json.dumps(sorted(invoice_numbers)),),
        )
        invoices = conn.execute(
            """
            SELECT json_extract(CAST(payload AS TEXT), '$.invoice_number'),
                   json_extract(CAST(payload AS TEXT), '$.received_at')
            FROM invoices
            """
        ).fetchall()
        missing = invoice_numbers.difference(number for number, _ in invoices)
        if missing:
            raise ValueError(f"Unknown invoice numbers: {', '.join(sorted(missing))}")

        conn.execute(
            """
            INSERT INTO batches (id, payload)
            SELECT batch.id, batch.payload FROM live.batches AS batch
            WHERE EXISTS (
                SELECT 1 FROM json_each(CAST(batch.payload AS TEXT), '$.invoice_ids') AS member
                JOIN invoices ON invoices.id = member.value
            )
            ORDER BY batch.rowid
            """
        )
        # Batch positions and ceilings are approval evidence. Keep the entire batch intact.
        unselected = conn.execute(
            """
            SELECT DISTINCT COALESCE(
                json_extract(CAST(original.payload AS TEXT), '$.invoice_number'), member.value
            )
            FROM batches AS batch, json_each(CAST(batch.payload AS TEXT), '$.invoice_ids') AS member
            LEFT JOIN live.invoices AS original ON original.id = member.value
            WHERE member.value NOT IN (SELECT id FROM invoices)
            """
        ).fetchall()
        if unselected:
            numbers = ", ".join(sorted(number for (number,) in unselected))
            raise ValueError(f"Select the other invoices in the linked batches: {numbers}")

        conn.execute(
            """
            INSERT INTO payouts (id, idempotency_key, active_vault, revision, payload, payment_identity)
            SELECT id, idempotency_key, active_vault, revision, payload, payment_identity
            FROM live.payouts
            WHERE COALESCE(json_extract(payload, '$.batch_id'), id) IN (SELECT id FROM batches)
            ORDER BY rowid
            """
        )
        conn.execute(
            """
            INSERT INTO payout_events (
                payout_id, seq, step, stellar_status, gaian_status,
                tx_hash, order_id, at, failure_reason, guard_result
            )
            SELECT payout_id, seq, step, stellar_status, gaian_status,
                   tx_hash, order_id, at, failure_reason, guard_result
            FROM live.payout_events WHERE payout_id IN (SELECT id FROM payouts)
            """
        )
        first_event = min(
            (datetime.fromisoformat(at) for (at,) in conn.execute("SELECT at FROM payout_events")),
            default=None,
        )
        return first_event or min(datetime.fromisoformat(at) for _, at in invoices)


def export_replay_snapshot(
    source: Path, invoice_numbers: Sequence[str], name: str, out_dir: Path
) -> Path:
    if not name.strip() or name in {".", ".."} or Path(name).name != name:
        raise ValueError("The recording name must be a filename stem")
    numbers = {number.strip() for number in invoice_numbers if number.strip()}
    if not numbers:
        raise ValueError("Select at least one invoice number")

    metadata_path = out_dir / f"{name}.json"
    database_path = metadata_path.with_suffix(".sqlite3")
    out_dir.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".snapshot-", dir=out_dir) as directory:
        staged_db = Path(directory) / database_path.name
        staged_metadata = Path(directory) / metadata_path.name
        recorded_at = _copy_rows(source, staged_db, numbers)
        demo = json.loads((PROJECT / "demo/invoices.json").read_bytes())
        simulation = json.loads(
            (PROJECT / "tests/fixtures/reflector/live/simulate.json").read_bytes()
        )
        data = {
            "format": 2,
            "name": name,
            "recordedAt": recorded_at.isoformat(),
            "network": "testnet",
            "reflector": recorded_fx_results(simulation),
            "annotations": {
                row["invoiceNumber"]: row["injectedText"]
                for row in demo["invoices"]
                if row["invoiceNumber"] in numbers
            },
        }
        staged_metadata.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        # Publish the database first so the manifest only becomes visible once both are ready.
        database_path.hardlink_to(staged_db)
        try:
            metadata_path.hardlink_to(staged_metadata)
        except OSError:
            database_path.unlink()
            raise
    return metadata_path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="Live SQLite database")
    parser.add_argument(
        "--invoices",
        required=True,
        help="Comma-separated invoice numbers, including every invoice in each linked batch",
    )
    parser.add_argument("--name", required=True, help="Recording name and output filename stem")
    parser.add_argument("--out-dir", type=Path, default=PROJECT / "demo/replay")
    args = parser.parse_args()
    try:
        metadata_path = export_replay_snapshot(
            args.source, args.invoices.split(","), args.name, args.out_dir
        )
    except (OSError, sqlite3.Error, ValueError) as error:
        parser.exit(1, f"Cannot export replay snapshot: {error}\n")
    print(metadata_path)


if __name__ == "__main__":
    main()
