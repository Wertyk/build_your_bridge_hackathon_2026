from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from threading import Barrier

import pytest

from countersign.adapters.sqlite.payout_repository import SQLitePayoutRepository
from countersign.application.ports import PayoutConflict, VaultBusy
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
from countersign.domain.vop import BankDetails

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
