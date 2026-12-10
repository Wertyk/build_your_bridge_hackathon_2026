import json
import sqlite3
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from countersign.adapters.sqlite.batch_repository import _BATCH, SQLiteBatchRepository
from countersign.domain.batch import Batch
from countersign.domain.payout import Quote

NOW = datetime(2026, 12, 10, 9, 0, tzinfo=UTC)


def _batch() -> Batch:
    quote = Quote(
        "quote", Decimal("95.8447980"), Decimal(2450000), "VND", NOW + timedelta(minutes=2)
    )
    return Batch.for_approval("batch", ("invoice",), 2, (quote,))


def _approved(batch: Batch, operator: str) -> Batch:
    return replace(batch, approvals=(*batch.approvals, (operator, NOW)))


def test_update_swaps_only_the_snapshot_the_caller_read(tmp_path):
    repo = SQLiteBatchRepository(tmp_path / "batches.sqlite3")
    batch = _batch()
    assert repo.add(batch)

    first = _approved(batch, "Alice")
    assert repo.update(batch, first)
    assert not repo.update(batch, _approved(batch, "Bob"))
    assert repo.get("batch") == first


def test_update_accepts_a_snapshot_written_before_a_field_was_added(tmp_path):
    path = tmp_path / "batches.sqlite3"
    repo = SQLiteBatchRepository(path)
    stored = json.loads(_BATCH.dump_json(_batch()))
    for quote in stored["quotes"]:
        del quote["recipient_name"]
    with sqlite3.connect(path) as conn:
        conn.execute("INSERT INTO batches VALUES (?, ?)", ("batch", json.dumps(stored).encode()))

    previous = repo.get("batch")
    assert previous is not None
    approved = _approved(previous, "Alice")

    assert repo.update(previous, approved)
    assert repo.get("batch") == approved
