"""Persist immutable payout snapshots with unique intents and atomic revisions."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from dataclasses import asdict, replace
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from typing import Any

from countersign.application.ports import (
    PaymentIdentityConflict,
    PayoutConflict,
    PayoutDuplicate,
    VaultBusy,
)
from countersign.domain.payout import (
    GaianStatus,
    Order,
    Payout,
    PayoutRail,
    PayoutState,
    Quote,
    SignedTransaction,
    StellarStatus,
    WithdrawalRef,
)
from countersign.domain.qr import QrError, parse_qr
from countersign.domain.vop import BankDetails
from countersign.domain.vop.engine import find_duplicate, payment_keys

from .payment_history import ACTIVE_INTENT, seen_payment_keys, table_exists

_SCHEMA = """
CREATE TABLE IF NOT EXISTS payouts (
    id TEXT PRIMARY KEY,
    idempotency_key TEXT NOT NULL UNIQUE,
    active_vault TEXT UNIQUE,
    revision INTEGER NOT NULL,
    payload TEXT NOT NULL,
    payment_identity TEXT
)
"""
_IDENTITY_INDEX = f"""
CREATE UNIQUE INDEX IF NOT EXISTS payouts_reserved_payment_identity ON payouts(payment_identity)
WHERE {ACTIVE_INTENT}
"""
_INSERT = f"""
INSERT INTO payouts (id, idempotency_key, active_vault, revision, payload, payment_identity)
VALUES (?, ?, ?, ?, ?, ?)
ON CONFLICT(id) DO NOTHING
ON CONFLICT(idempotency_key) DO NOTHING
ON CONFLICT(payment_identity) WHERE {ACTIVE_INTENT} DO NOTHING
"""
_UPDATE = """
UPDATE payouts SET active_vault = ?, revision = ?, payload = ?
WHERE id = ? AND idempotency_key = ? AND revision = ? AND payment_identity IS ?
"""
_BATCH_REQUESTS = """
CREATE TABLE IF NOT EXISTS batch_payout_requests (
    batch_id TEXT NOT NULL,
    request_key TEXT NOT NULL,
    payout_id TEXT NOT NULL,
    PRIMARY KEY (batch_id, request_key)
)
"""
_BATCH_QUEUE = """
SELECT payload, revision FROM payouts WHERE json_extract(payload, '$.batch_id') = ? ORDER BY rowid
"""
_BATCH_RESPONSE = """
SELECT payout_id FROM batch_payout_requests WHERE batch_id = ? AND request_key = ?
"""


class PayoutMigrationError(RuntimeError):
    """The existing payout records need reconciliation before migration."""


def _standalone(conn: sqlite3.Connection) -> str:
    conditions = ["json_extract(payload, '$.batch_id') IS NULL"]
    for table in ("batches", "invoices"):
        if table_exists(conn, table):
            conditions.append(f"NOT EXISTS (SELECT 1 FROM {table} WHERE {table}.id = payouts.id)")
    return " AND ".join(conditions)


def _payment_identity(qr: str) -> str | None:
    try:
        keys = payment_keys(parse_qr(qr))
    except QrError:
        return None
    return keys.payment_identity if keys is not None else None


def _encode_value(value: object) -> str:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    raise TypeError(f"Cannot persist {type(value).__name__}")


def _encode_snapshot(payout: Payout) -> str:
    fields = asdict(payout)
    del fields["revision"]
    return json.dumps(fields, default=_encode_value, separators=(",", ":"))


def _decode_snapshot(payload: str, revision: int) -> Payout:
    fields: dict[str, Any] = json.loads(payload)
    fields["recipient"] = BankDetails(**fields["recipient"])
    for name in ("withdrawal_started_at", "paid_at"):
        if (at := fields.get(name)) is not None:
            fields[name] = datetime.fromisoformat(at)
    if fields["rail"] is not None:
        fields["rail"] = PayoutRail(**fields["rail"])
    if fields["withdrawal_ref"] is not None:
        fields["withdrawal_ref"] = WithdrawalRef(**fields["withdrawal_ref"])
    if (quote := fields["quote"]) is not None:
        quote["usdc_amount"] = Decimal(quote["usdc_amount"])
        quote["fiat_amount"] = Decimal(quote["fiat_amount"])
        quote["expires_at"] = datetime.fromisoformat(quote["expires_at"])
        if (rate := quote.get("rate")) is not None:
            quote["rate"] = Decimal(rate)
        if (recipient := quote.get("recipient")) is not None:
            quote["recipient"] = BankDetails(**recipient)
        fields["quote"] = Quote(**quote)
    if (order := fields["order"]) is not None:
        order["settlement_amount"] = Decimal(order["settlement_amount"])
        order["expires_at"] = datetime.fromisoformat(order["expires_at"])
        order["status"] = GaianStatus(order["status"])
        fields["order"] = Order(**order)
    for name in ("payment", "remainder"):
        if (signed := fields[name]) is not None:
            if signed["expires_at"] is not None:
                signed["expires_at"] = datetime.fromisoformat(signed["expires_at"])
            fields[name] = SignedTransaction(**signed)
    fields["fiat_amount"] = Decimal(fields["fiat_amount"])
    fields["approved_ceiling"] = Decimal(fields["approved_ceiling"])
    fields["state"] = PayoutState(fields["state"])
    fields["stellar_status"] = StellarStatus(fields["stellar_status"])
    fields["gaian_status"] = GaianStatus(fields["gaian_status"])
    if fields["outcome"] is not None:
        fields["outcome"] = PayoutState(fields["outcome"])
    return Payout(**fields, revision=revision)


class SQLitePayoutRepository:
    """File-backed repository. Each operation has its own SQLite connection."""

    def __init__(self, path: str | Path) -> None:
        self._path = path
        with closing(sqlite3.connect(self._path)) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(_SCHEMA)
            conn.execute(_BATCH_REQUESTS)
            conn.execute(
                "CREATE INDEX IF NOT EXISTS payouts_batch ON payouts(json_extract(payload, '$.batch_id'))"
            )
            if "payment_identity" not in {
                row[1] for row in conn.execute("PRAGMA table_info(payouts)")
            }:
                conn.execute("ALTER TABLE payouts ADD COLUMN payment_identity TEXT")
                rows = conn.execute("SELECT id, json_extract(payload, '$.qr') FROM payouts")
                conn.executemany(
                    "UPDATE payouts SET payment_identity = ? WHERE id = ?",
                    ((_payment_identity(qr), payout_id) for payout_id, qr in rows),
                )
            legacy_index = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'index' "
                "AND name = 'payouts_active_payment_identity'"
            ).fetchone()
            if legacy_index:
                # The old executor recorded proven Stellar expiry only in the failure message.
                conn.execute(
                    """
                    UPDATE payouts SET payload = json_set(payload, '$.stellar_status', 'expired')
                    WHERE json_extract(payload, '$.outcome') = 'expired'
                      AND json_extract(payload, '$.stellar_status') IN ('none', 'submitted')
                      AND json_extract(payload, '$.failure_reason') = 'Stellar payment expired'
                    """
                )
                conn.execute("DROP INDEX payouts_active_payment_identity")
            try:
                conn.execute(_IDENTITY_INDEX)
            except sqlite3.IntegrityError as error:
                raise PayoutMigrationError(
                    "Cannot migrate payouts: multiple payouts have the same payment intent. "
                    "Reconcile the existing payouts before restarting."
                ) from error

    def get(self, payout_id: str) -> Payout | None:
        with closing(sqlite3.connect(self._path)) as conn:
            row = conn.execute(
                "SELECT payload, revision FROM payouts WHERE id = ?", (payout_id,)
            ).fetchone()
        return _decode_snapshot(*row) if row is not None else None

    def get_by_idempotency_key(self, idempotency_key: str) -> Payout | None:
        with closing(sqlite3.connect(self._path)) as conn:
            row = conn.execute(
                "SELECT payload, revision FROM payouts WHERE idempotency_key = ?",
                (idempotency_key,),
            ).fetchone()
        return _decode_snapshot(*row) if row is not None else None

    def find_active_by_qr(self, qr: str) -> Payout | None:
        with closing(sqlite3.connect(self._path)) as conn:
            row = self._find_intent(conn, _payment_identity(qr))
        return _decode_snapshot(row[1], row[2]) if row is not None else None

    def find_for_cli_by_qr(self, qr: str) -> Payout | None:
        with closing(sqlite3.connect(self._path)) as conn:
            conn.execute("BEGIN")
            row = self._find_cli_intent(conn, _payment_identity(qr))
        return _decode_snapshot(row[1], row[2]) if row is not None else None

    @staticmethod
    def _find_cli_intent(
        conn: sqlite3.Connection, identity: str | None
    ) -> tuple[str, str, int] | None:
        if identity is None:
            return None
        # A failed payout can release its payment identity before releasing its vault.
        unsettled = f"""(active_vault IS NOT NULL AND (
            json_extract(payload, '$.outcome') IN ('failed', 'expired', 'cancelled')
            OR (json_extract(payload, '$.state') = 'needs_reapproval' AND {_standalone(conn)})
        ))"""
        return conn.execute(
            f"""SELECT id, payload, revision FROM payouts
                WHERE payment_identity = ? AND ({unsettled} OR {ACTIVE_INTENT})
                ORDER BY {unsettled} DESC LIMIT 1""",
            (identity,),
        ).fetchone()

    @staticmethod
    def _find_intent(conn: sqlite3.Connection, identity: str | None) -> tuple[str, str, int] | None:
        if identity is None:
            return None
        return conn.execute(
            f"SELECT id, payload, revision FROM payouts WHERE payment_identity = ? AND {ACTIVE_INTENT}",
            (identity,),
        ).fetchone()

    def list(self) -> list[Payout]:
        with closing(sqlite3.connect(self._path)) as conn:
            rows = conn.execute("SELECT payload, revision FROM payouts ORDER BY id").fetchall()
        return [_decode_snapshot(*row) for row in rows]

    def list_for_batch(self, batch_id: str) -> list[Payout]:
        with closing(sqlite3.connect(self._path)) as conn:
            return self._batch_queue(conn, batch_id)

    @staticmethod
    def _batch_queue(conn: sqlite3.Connection, batch_id: str) -> list[Payout]:
        return [_decode_snapshot(*row) for row in conn.execute(_BATCH_QUEUE, (batch_id,))]

    def get_batch_request(self, batch_id: str, key: str) -> str | None:
        with closing(sqlite3.connect(self._path)) as conn:
            row = conn.execute(_BATCH_RESPONSE, (batch_id, key)).fetchone()
        return row[0] if row is not None else None

    def enqueue_batch(
        self,
        batch_id: str,
        key: str,
        previous: list[Payout],
        attempts: list[Payout],
        response_id: str,
    ) -> bool:
        with closing(sqlite3.connect(self._path)) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            if (
                conn.execute(_BATCH_RESPONSE, (batch_id, key)).fetchone()
                or self._batch_queue(conn, batch_id) != previous
            ):
                return False
            for attempt in attempts:
                saved = replace(attempt, revision=1)
                self._insert(conn, saved, _encode_snapshot(saved), _payment_identity(saved.qr))
            conn.execute(
                "INSERT INTO batch_payout_requests VALUES (?, ?, ?)", (batch_id, key, response_id)
            )
        return True

    def find_by_withdrawal_id(self, withdrawal_id: str) -> Payout | None:
        return self._find_by_provider_id("$.withdrawal_ref.id", withdrawal_id)

    def find_by_order_id(self, order_id: str) -> Payout | None:
        return self._find_by_provider_id("$.order.id", order_id)

    def _find_by_provider_id(self, json_path: str, provider_id: str) -> Payout | None:
        with closing(sqlite3.connect(self._path)) as conn:
            rows = conn.execute(
                "SELECT payload, revision FROM payouts WHERE json_extract(payload, ?) = ? LIMIT 2",
                (json_path, provider_id),
            ).fetchall()
        return _decode_snapshot(*rows[0]) if len(rows) == 1 else None

    def _insert(
        self, conn: sqlite3.Connection, saved: Payout, payload: str, identity: str | None
    ) -> None:
        cursor = conn.execute(
            _INSERT,
            (
                saved.id,
                saved.idempotency_key,
                saved.active_vault,
                saved.revision,
                payload,
                identity,
            ),
        )
        if cursor.rowcount == 1:
            return
        if not conn.execute(
            "SELECT 1 FROM payouts WHERE id = ? OR idempotency_key = ?",
            (saved.id, saved.idempotency_key),
        ).fetchone():
            existing = self._find_intent(conn, identity)
            if existing is not None:
                raise PaymentIdentityConflict(existing[0])
        raise PayoutConflict(saved.id)

    def add_standalone(self, payout: Payout) -> Payout:
        if payout.revision or payout.batch_id is not None:
            raise ValueError("Expected a new standalone payout")
        qr = parse_qr(payout.qr)
        keys = payment_keys(qr)
        identity = keys.payment_identity if keys is not None else None
        saved = replace(payout, revision=1)
        with closing(sqlite3.connect(self._path)) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            if existing := self._find_cli_intent(conn, identity):
                raise PaymentIdentityConflict(existing[0])
            duplicate, _ = find_duplicate(
                invoice_hash=sha256(qr.raw.encode()).hexdigest(),
                keys=keys,
                seen_invoices=seen_payment_keys(conn),
            )
            if duplicate is not None:
                raise PayoutDuplicate(duplicate)
            self._insert(conn, saved, _encode_snapshot(saved), identity)
        return saved

    def save_standalone_cancellation(self, payout: Payout) -> Payout | None:
        """Save the cancellation only if the held payout has not changed or joined a batch."""
        saved = replace(payout, revision=payout.revision + 1)
        with closing(sqlite3.connect(self._path)) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            if not self._update(conn, saved, _payment_identity(saved.qr), standalone=True):
                return None
        return saved

    @staticmethod
    def _update(
        conn: sqlite3.Connection, saved: Payout, identity: str | None, *, standalone: bool = False
    ) -> bool:
        query = f"{_UPDATE} AND {_standalone(conn)}" if standalone else _UPDATE
        cursor = conn.execute(
            query,
            (
                saved.active_vault,
                saved.revision,
                _encode_snapshot(saved),
                saved.id,
                saved.idempotency_key,
                saved.revision - 1,
                identity,
            ),
        )
        return cursor.rowcount == 1

    def save(self, payout: Payout) -> Payout:
        saved = replace(payout, revision=payout.revision + 1)
        identity = _payment_identity(saved.qr)
        try:
            with closing(sqlite3.connect(self._path)) as conn, conn:
                if payout.revision == 0:
                    self._insert(conn, saved, _encode_snapshot(saved), identity)
                elif not self._update(conn, saved, identity):
                    raise PayoutConflict(payout.id)
        except sqlite3.IntegrityError as error:
            # The INSERT handles ID/key conflicts explicitly; UPDATE leaves both columns intact.
            if error.sqlite_errorname == "SQLITE_CONSTRAINT_UNIQUE":
                raise VaultBusy(saved.active_vault) from error
            raise
        return saved
