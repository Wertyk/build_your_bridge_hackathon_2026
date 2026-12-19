import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from threading import Barrier

import pytest

from countersign.adapters.sqlite.payout_repository import SQLitePayoutRepository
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
from countersign.domain.qr import generate_vietqr
from countersign.domain.vop import BankDetails, VopOutcome

D = Decimal
NOW = datetime(2026, 12, 10, tzinfo=UTC)
RAIL = PayoutRail("vault", "treasury", "test network", "issuer")
RECIPIENT = BankDetails("970407", "00123456")


@pytest.fixture(params=["memory", "sqlite"])
def repository(request, tmp_path, monkeypatch):
    if request.param == "memory":
        with monkeypatch.context() as imports:
            imports.syspath_prepend(str(Path(__file__).resolve().parents[1] / "application"))
            from test_payout_repository import MemoryPayoutRepository

            return MemoryPayoutRepository()
    return SQLitePayoutRepository(tmp_path / "payouts.sqlite")


def payout(payout_id="payout", key="key"):
    return Payout(payout_id, key, "qr", D("150.1234567"), "VND", D("10.1234567"), RECIPIENT)


def test_get_list_and_update(repository):
    assert repository.get("unknown") is None
    assert repository.get_by_idempotency_key("unknown") is None
    assert repository.list() == []
    first = repository.save(payout())
    second = repository.save(payout("other", "other-key"))
    assert first.revision == 1
    assert repository.get("payout") == first
    assert repository.get_by_idempotency_key("key") == first
    updated = repository.save(replace(first, failure_reason="test update"))
    assert updated.revision == 2
    assert set(repository.list()) == {updated, second}


def test_duplicate_ids_keys_and_stale_saves_are_rejected(repository):
    first = repository.save(payout())
    with pytest.raises(PayoutConflict):
        repository.save(payout("other", "key"))
    with pytest.raises(PayoutConflict):
        repository.save(payout("payout", "different-key"))
    with pytest.raises(PayoutConflict):
        repository.save(replace(first, idempotency_key="different-key"))
    latest = repository.save(first)
    with pytest.raises(PayoutConflict):
        repository.save(first)
    assert repository.get("payout") == latest
    assert repository.get("other") is None


def test_serializes_active_payouts_using_same_vault(repository):
    first = repository.save(replace(payout(), rail=RAIL))
    other = repository.save(payout("other", "other-key"))
    with pytest.raises(VaultBusy):
        repository.save(replace(other, rail=RAIL))
    failed = repository.save(first.transition(PayoutState.FAILED))
    with pytest.raises(VaultBusy):
        repository.save(replace(other, rail=RAIL))
    repository.save(failed.transition(PayoutState.REMAINDER_RETURNED))
    assert repository.save(replace(other, rail=RAIL)).active_vault == RAIL.vault_address


def test_round_trips_the_persisted_provider_references(repository):
    quote = Quote("quote", D("9.0000001"), D("150.1234567"), "VND", NOW, recipient=RECIPIENT)
    order = Order("order", "gaian", "memo", "unsigned", NOW, quote.usdc_amount)
    payment = SignedTransaction("signed", "payment-hash")
    remainder = SignedTransaction("signed-return", "refund-hash", NOW)
    loaded = repository.save(
        replace(
            payout(),
            rail=RAIL,
            withdrawal_started_at=NOW,
            withdrawal_ref=WithdrawalRef("ref"),
            withdrawal_tx_hash="funded-hash",
            quote=quote,
            order_request_key="order-key",
            order=order,
            payment=payment,
            remainder=remainder,
            stellar_status=StellarStatus.CONFIRMED,
            gaian_status=GaianStatus.COMPLETED,
            outcome=PayoutState.COMPLETED,
            state=PayoutState.REMAINDER_RETURNED,
        )
    )
    restored = repository.get("payout")
    assert restored == loaded
    assert repository.find_by_withdrawal_id("ref") == restored
    assert repository.find_by_order_id("order") == restored
    assert repository.find_by_withdrawal_id("unknown") is None
    assert repository.find_by_order_id("unknown") is None
    assert restored.recipient == restored.quote.recipient == RECIPIENT
    assert str(restored.quote.usdc_amount) == "9.0000001"
    assert restored.quote.expires_at.tzinfo == UTC
    assert restored.stellar_status is StellarStatus.CONFIRMED
    assert restored.gaian_status is GaianStatus.COMPLETED


def test_sqlite_restarts_with_same_intent_and_revision(tmp_path):
    path = tmp_path / "payouts.sqlite"
    saved = SQLitePayoutRepository(path).save(
        replace(payout(), rail=RAIL, order_request_key="intent")
    )
    reopened = SQLitePayoutRepository(path)
    assert reopened.get_by_idempotency_key("key") == saved
    assert reopened.save(saved).revision == 2
    with pytest.raises(PayoutConflict):
        SQLitePayoutRepository(path).save(saved)


def test_sqlite_claims_one_vault_owner_across_connections(tmp_path):
    path = tmp_path / "payouts.sqlite"
    repo = SQLitePayoutRepository(path)
    first = repo.save(payout())
    second = repo.save(payout("other", "other-key"))
    barrier = Barrier(2)

    def claim(candidate):
        connection = SQLitePayoutRepository(path)
        barrier.wait(timeout=3)
        try:
            return connection.save(replace(candidate, rail=RAIL))
        except VaultBusy:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        claims = list(pool.map(claim, (first, second)))
    assert sum(claim is not None for claim in claims) == 1
    assert sum(record.active_vault == RAIL.vault_address for record in repo.list()) == 1


def payment_qr(*, reencoded=False, purpose="INVOICE 42"):
    return generate_vietqr(
        bank_bin=RECIPIENT.bank_bin,
        account_number=RECIPIENT.account_number,
        amount=D("150.1234567"),
        merchant_name="Synthetic Shop" if reencoded else None,
        purpose="invoice  42" if reencoded else purpose,
    )


def test_sqlite_claims_one_payment_intent_across_connections(tmp_path):
    path = tmp_path / "payouts.sqlite"
    barrier = Barrier(2)

    def claim(candidate):
        repo = SQLitePayoutRepository(path)
        barrier.wait(timeout=5)
        try:
            return repo.save(candidate).id, True
        except PayoutConflict as error:
            return str(error), False

    candidates = (
        replace(payout(), qr=payment_qr()),
        replace(payout("other", "other-key"), qr=payment_qr(reencoded=True)),
    )
    with ThreadPoolExecutor(max_workers=2) as pool:
        claims = list(pool.map(claim, candidates))

    (saved,) = SQLitePayoutRepository(path).list()
    assert set(claims) == {(saved.id, True), (saved.id, False)}


def test_standalone_duplicate_check_and_insert_are_atomic(repository):
    barrier = Barrier(2)

    def claim(candidate):
        barrier.wait(timeout=5)
        try:
            return repository.add_standalone(candidate)
        except PayoutDuplicate as error:
            return error.outcome

    candidates = (
        replace(payout(), qr=payment_qr()),
        replace(payout("other", "other-key"), qr=payment_qr(purpose="INVOICE 43")),
    )
    with ThreadPoolExecutor(max_workers=2) as pool:
        claims = list(pool.map(claim, candidates))

    (saved,) = repository.list()
    assert set(claims) == {saved, VopOutcome.POSSIBLE_DUPLICATE}


def test_sqlite_prioritizes_an_unsettled_vault_over_an_active_intent(tmp_path):
    repo = SQLitePayoutRepository(tmp_path / "payouts.sqlite")
    failed = repo.save(replace(payout(), qr=payment_qr(), rail=RAIL).transition(PayoutState.FAILED))
    repeated = replace(payout("other", "other-key"), qr=payment_qr(reencoded=True))
    # An attempt saved by the old CLI had an active intent but could not claim the vault.
    active = repo.save(repeated)

    assert repo.find_active_by_qr(repeated.qr) == active
    assert repo.find_for_cli_by_qr(repeated.qr) == failed
    with pytest.raises(PaymentIdentityConflict) as conflict:
        repo.add_standalone(replace(repeated, id="third", idempotency_key="third-key"))
    assert conflict.value.payout_id == failed.id

    repo.save(failed.transition(PayoutState.REMAINDER_RETURNED))
    assert repo.find_for_cli_by_qr(repeated.qr) == active


@pytest.mark.parametrize(
    "terminal", [PayoutState.FAILED, PayoutState.EXPIRED, PayoutState.CANCELLED]
)
def test_sqlite_releases_payment_identity_after_unsuccessful_outcome(tmp_path, terminal):
    repo = SQLitePayoutRepository(tmp_path / "payouts.sqlite")
    first = repo.save(replace(payout(), qr=payment_qr()))
    repeated = replace(payout("other", "other-key"), qr=payment_qr(reencoded=True))
    with pytest.raises(PayoutConflict, match="^payout$"):
        repo.save(repeated)

    failed = repo.save(replace(first, state=PayoutState.REMAINDER_RETURNED, outcome=terminal))

    assert repo.save(repeated).id == "other"
    assert repo.get(first.id) == failed


@pytest.mark.parametrize(
    ("status", "reason", "retryable"),
    [
        (StellarStatus.CONFIRMED, "Gaian payout failed", False),
        (StellarStatus.SUBMITTED, "Gaian payout expired", False),
        (StellarStatus.SUBMITTED, "Stellar payment expired", True),
        (StellarStatus.FAILED, "Stellar rejected the payment", True),
        (StellarStatus.EXPIRED, "Stellar payment expired", True),
    ],
)
def test_migration_reserves_uncertain_or_confirmed_payment_intents(
    tmp_path, status, reason, retryable
):
    path = tmp_path / "payouts.sqlite"
    repo = SQLitePayoutRepository(path)
    saved = repo.save(
        replace(
            payout(),
            qr=payment_qr(),
            state=PayoutState.REMAINDER_RETURNED,
            outcome=PayoutState.EXPIRED if "expired" in reason else PayoutState.FAILED,
            payment=SignedTransaction("signed", "payment-hash"),
            stellar_status=status,
            failure_reason=reason,
        )
    )
    with sqlite3.connect(path) as conn:
        conn.execute("DROP INDEX payouts_reserved_payment_identity")
        conn.execute(
            "CREATE UNIQUE INDEX payouts_active_payment_identity ON payouts(payment_identity) "
            "WHERE COALESCE(json_extract(payload, '$.outcome'), '') NOT IN ('failed', 'expired', 'cancelled')"
        )
    reopened = SQLitePayoutRepository(path)
    assert reopened.get(saved.id).can_retry() is retryable
    repeated = replace(payout("other", "other-key"), qr=payment_qr(reencoded=True))
    if retryable:
        assert reopened.find_active_by_qr(saved.qr) is None
        assert reopened.save(repeated).id == "other"
    else:
        assert reopened.find_active_by_qr(saved.qr).id == saved.id
        with pytest.raises(PaymentIdentityConflict):
            reopened.save(repeated)


@pytest.mark.parametrize("duplicate", [False, True])
def test_sqlite_migrates_old_payouts_atomically(tmp_path, duplicate):
    path = tmp_path / "payouts.sqlite"
    first = replace(payout(), qr=payment_qr(), revision=1)
    repeated = replace(payout("other", "other-key"), qr=payment_qr(reencoded=True))
    with sqlite3.connect(path) as conn:
        conn.execute(
            "CREATE TABLE payouts (id TEXT PRIMARY KEY, idempotency_key TEXT NOT NULL UNIQUE, "
            "active_vault TEXT UNIQUE, revision INTEGER NOT NULL, payload TEXT NOT NULL)"
        )
        for saved in (first, repeated) if duplicate else (first,):
            fields = asdict(saved)
            del fields["revision"]
            conn.execute(
                "INSERT INTO payouts VALUES (?, ?, ?, ?, ?)",
                (saved.id, saved.idempotency_key, None, 1, json.dumps(fields, default=str)),
            )

    if duplicate:
        with pytest.raises(RuntimeError, match="multiple payouts.*same payment intent"):
            SQLitePayoutRepository(path)
        with sqlite3.connect(path) as conn:
            assert "payment_identity" not in {
                row[1] for row in conn.execute("PRAGMA table_info(payouts)")
            }
            assert conn.execute("SELECT count(*) FROM payouts").fetchone() == (2,)
    else:
        repo = SQLitePayoutRepository(path)
        assert repo.get(first.id) == first
        with pytest.raises(PayoutConflict, match="^payout$"):
            repo.save(repeated)
        assert SQLitePayoutRepository(path).list() == [first]
