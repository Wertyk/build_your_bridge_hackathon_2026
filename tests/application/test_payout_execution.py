from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from threading import Event

import pytest
from test_payout_repository import MemoryPayoutRepository

from countersign.application.execute_payout import ExecutePayout
from countersign.domain.payout import (
    GaianStatus,
    LedgerStatus,
    Order,
    OrderStatus,
    Payout,
    PayoutRail,
    PayoutState,
    PolicyDenied,
    Quote,
    QuoteExpired,
    SignedTransaction,
    StellarStatus,
    Withdrawal,
    WithdrawalRef,
    WithdrawalStatus,
    XdrRejected,
)
from countersign.domain.xdr_guard import Check, GuardResult

S = PayoutState
NOW = datetime(2026, 12, 10, tzinfo=UTC)
RAIL = PayoutRail("vault", "treasury", "test network", "issuer")
D = Decimal


@dataclass
class FixedClock:
    time: datetime = NOW

    def now(self):
        return self.time


class Gateways:
    def __init__(self, clock):
        self.clock = clock
        self.balance = D(0)
        self.withdrawal_state = WithdrawalStatus.SUCCESS
        self.withdrawals = {}
        self.quotes = []
        self.price = D(8)
        self.order_price = None
        self.orders = {}
        self.transactions = {}
        self.unindexed = set()
        self.envelopes = {}
        self.status = OrderStatus(GaianStatus.AWAITING_DEPOSIT)
        self.logs = []
        self.timeout = None
        self.policy_denied = False
        self.guard_ok = True
        self.reject_on_sign = False
        self.expire_on_order = False
        self.hide_recovered_order = False
        self.payout_status = GaianStatus.COMPLETED

    def _record(self, method):
        self.logs.append(method)
        if self.timeout == method:
            self.timeout = None
            raise TimeoutError(method)

    def request_withdrawal(self, amount, destination, idempotency_key):
        assert destination == RAIL.vault_address
        ref = self.withdrawals.setdefault(idempotency_key, WithdrawalRef("withdrawal"))
        if self.policy_denied:
            self.withdrawals.pop(idempotency_key)
            raise PolicyDenied
        self._record("withdrawal")
        return ref

    def withdrawal_status(self, ref):
        assert ref in self.withdrawals.values()
        self._record("withdrawal_status")
        return Withdrawal(
            self.withdrawal_state, "funding-hash" if self.withdrawal_state == "SUCCESS" else None
        )

    def usdc_balance(self, address):
        assert address == RAIL.vault_address
        self._record("balance")
        return self.balance

    def quote(self, qr, fiat_amount, fiat_currency):
        assert qr == "qr"
        assert self.balance >= D(10)
        self._record("quote")
        quote = Quote(
            str(len(self.quotes)),
            self.price,
            fiat_amount,
            fiat_currency,
            self.clock.now() + timedelta(seconds=120),
        )
        self.quotes.append(quote)
        return quote

    def place_order(self, quote_id, payer_address, idempotency_key):
        assert payer_address == RAIL.vault_address
        assert idempotency_key not in self.orders
        quote = self.quotes[int(quote_id)]
        if self.expire_on_order:
            self.expire_on_order = False
            self.clock.time = quote.expires_at
            raise QuoteExpired
        order = Order(
            "order",
            "gaian",
            "memo",
            "unsigned",
            self.clock.now() + timedelta(minutes=5),
            self.order_price if self.order_price is not None else quote.usdc_amount,
        )
        self.orders[idempotency_key] = order
        self._record("place_order")
        return order

    def recover_order(self, quote_id, payer_address, idempotency_key):
        self._record("recover_order")
        if self.hide_recovered_order:
            return None
        return self.orders.get(idempotency_key)

    def order_status(self, order_id):
        assert order_id == "order"
        self._record("order_status")
        return self.status

    def verify(self, order_id, tx_hash):
        assert (order_id, tx_hash) == ("order", "payment-hash")
        self.status = OrderStatus(self.payout_status, tx_hash)
        self._record("verify")

    def check_xdr(self, encoded_xdr, expected):
        self._record("check_xdr")
        order = next(iter(self.orders.values()))
        assert encoded_xdr == order.encoded_xdr
        assert expected.amount == order.settlement_amount
        assert (expected.destination, expected.memo) == (order.deposit_address, order.memo)
        assert expected.expires_at == int(order.expires_at.timestamp())
        assert (expected.source, expected.usdc_issuer, expected.network_passphrase) == (
            RAIL.vault_address,
            RAIL.usdc_issuer,
            RAIL.network_passphrase,
        )
        return GuardResult((Check("memo", self.guard_ok, "memo", "other"),))

    def sign_if_valid(self, encoded_xdr, expected):
        self._record("sign_if_valid")
        if self.reject_on_sign:
            raise XdrRejected(GuardResult((Check("memo", False, "memo", "other"),)))
        txn = SignedTransaction("signed-payment", "payment-hash")
        self.envelopes[txn.xdr] = (txn.tx_hash, expected.amount)
        return txn

    def submit(self, signed_xdr):
        tx_hash, transfer = self.envelopes[signed_xdr]
        if tx_hash not in self.transactions:
            self.balance -= transfer
            self.transactions[tx_hash] = LedgerStatus.CONFIRMED
        self._record(signed_xdr)
        return tx_hash

    def find_transaction(self, tx_hash, *, expires_at=None):
        self._record(f"find:{tx_hash}")
        if tx_hash in self.unindexed:
            return LedgerStatus.NOT_FOUND
        return self.transactions.get(tx_hash, LedgerStatus.NOT_FOUND)

    def prepare_remainder(self, amount, treasury_address):
        self._record("prepare_remainder")
        assert treasury_address == RAIL.treasury_address
        txn = SignedTransaction("signed-remainder", "remainder-hash")
        self.envelopes[txn.xdr] = (txn.tx_hash, amount)
        return txn


class Events(list):
    def publish(self, payout_id, event):
        assert payout_id == "payout"
        self.append(event)


@pytest.fixture
def scenario():
    repo = MemoryPayoutRepository()
    repo.save(Payout("payout", "key", "qr", D(150), "VND", D(10)))
    clock = FixedClock()
    gateways = Gateways(clock)
    events = Events()
    execute = ExecutePayout(repo, gateways, gateways, gateways, events, clock, RAIL)
    return execute, repo, gateways, clock, events


def test_treasury_to_vault_to_gaian_and_refund_with_separate_statuses(scenario):
    execute, _, gateways, clock, events = scenario
    gateways.withdrawal_state = WithdrawalStatus.EXECUTED
    gateways.balance = D(10)
    assert execute.run("payout").state == S.WITHDRAWAL_REQUESTED
    assert not gateways.quotes
    gateways.withdrawal_state = WithdrawalStatus.SUCCESS
    gateways.balance = D("9.9999999")
    assert execute.run("payout").state == S.WITHDRAWAL_REQUESTED
    assert not gateways.quotes
    gateways.balance = D(10)
    payout = execute.run("payout")
    assert payout.state == S.REMAINDER_RETURNED
    assert payout.outcome == S.COMPLETED
    assert payout.withdrawal_tx_hash == "funding-hash"
    assert payout.order.id == "order"
    assert payout.payment.tx_hash == "payment-hash"
    assert payout.remainder.tx_hash == "remainder-hash"
    assert gateways.balance == 0
    assert [event.step for event in events] == [
        S.WITHDRAWAL_REQUESTED,
        S.VAULT_FUNDED,
        S.QUOTED,
        S.ORDERED,
        S.XDR_VERIFIED,
        S.SIGNED,
        S.SUBMITTED,
        S.SUBMITTED,
        S.GAIAN_VERIFIED,
        S.COMPLETED,
        S.REMAINDER_RETURNED,
    ]
    submitted = [event for event in events if event.step == S.SUBMITTED]
    assert [event.stellar_status for event in submitted] == [
        StellarStatus.SUBMITTED,
        StellarStatus.CONFIRMED,
    ]
    assert all(event.gaian_status == GaianStatus.AWAITING_DEPOSIT for event in submitted)
    assert submitted[-1].tx_hash == "payment-hash"
    assert submitted[-1].order_id == "order"
    assert all(event.at == clock.now() for event in events)
    assert events[-1].gaian_status == GaianStatus.COMPLETED
    logs = gateways.logs.copy()
    assert execute.run("payout") == payout
    assert gateways.logs == logs


@pytest.mark.parametrize(
    "fresh_price,state", [("9", S.REMAINDER_RETURNED), ("10.0000001", S.NEEDS_REAPPROVAL)]
)
def test_requote_at_expiry_after_funding(scenario, fresh_price, state):
    execute, _, gateways, clock, _ = scenario
    gateways.balance = D(10)
    for step in (S.WITHDRAWAL_REQUESTED, S.VAULT_FUNDED, S.QUOTED):
        assert execute.step("payout").state == step
    clock.time = gateways.quotes[0].expires_at
    gateways.price = D(fresh_price)
    payout = execute.run("payout")
    assert payout.state == state
    assert len(gateways.quotes) == 2
    assert len(gateways.withdrawals) == 1
    assert len(gateways.orders) == (0 if state == S.NEEDS_REAPPROVAL else 1)


def test_requotes_when_gaian_definitively_rejects_expired_quote(scenario):
    execute, _, gateways, _, _ = scenario
    gateways.balance = D(10)
    gateways.expire_on_order = True
    assert execute.run("payout").outcome == S.COMPLETED
    assert len(gateways.quotes) == 2
    assert len(gateways.orders) == 1


@pytest.mark.parametrize(
    "stage",
    [
        "withdrawal",
        "withdrawal_status",
        "balance",
        "quote",
        "place_order",
        "check_xdr",
        "sign_if_valid",
        "find:payment-hash",
        "signed-payment",
        "order_status",
        "verify",
        "prepare_remainder",
        "find:remainder-hash",
        "signed-remainder",
    ],
)
def test_retry_from_persisted_state_after_timeout(scenario, stage):
    execute, repo, gateways, clock, events = scenario
    gateways.balance = D(10)
    gateways.timeout = stage
    with pytest.raises(TimeoutError, match=stage):
        execute.run("payout")
    if stage == "place_order":
        clock.time = gateways.quotes[0].expires_at
    restarted = ExecutePayout(repo, gateways, gateways, gateways, events, clock, RAIL)
    payout = restarted.run("payout")
    assert payout.outcome == S.COMPLETED
    assert payout.state == S.REMAINDER_RETURNED
    assert len(gateways.withdrawals) == len(gateways.orders) == 1
    assert gateways.transactions == {
        "payment-hash": LedgerStatus.CONFIRMED,
        "remainder-hash": LedgerStatus.CONFIRMED,
    }
    assert gateways.logs.count("signed-payment") == 1
    assert gateways.logs.count("signed-remainder") == 1
    assert gateways.logs.count("verify") == 1
    if stage == "place_order":
        assert "recover_order" in gateways.logs


def test_publisher_timeout_keeps_saved_withdrawal(scenario, monkeypatch):
    execute, repo, gateways, _, events = scenario
    gateways.balance = D(10)
    publish = events.publish

    def timeout(*args):
        raise TimeoutError("publish")

    monkeypatch.setattr(events, "publish", timeout)
    with pytest.raises(TimeoutError, match="publish"):
        execute.run("payout")
    assert repo.get("payout").state == S.WITHDRAWAL_REQUESTED

    monkeypatch.setattr(events, "publish", publish)
    assert execute.run("payout").outcome == S.COMPLETED
    assert gateways.logs.count("withdrawal") == 1


def test_ambiguous_order_creation_stays_on_same_quote_after_its_expiration(scenario):
    execute, _, gateways, clock, _ = scenario
    gateways.balance = D(10)
    gateways.timeout = "place_order"
    with pytest.raises(TimeoutError):
        execute.run("payout")
    gateways.hide_recovered_order = True
    clock.time = gateways.quotes[0].expires_at
    assert execute.run("payout").state == S.QUOTED
    assert len(gateways.quotes) == 1
    assert gateways.logs.count("place_order") == 1
    assert not gateways.transactions


def test_concurrent_click_does_not_send_another_order_request(scenario, monkeypatch):
    execute, _, gateways, _, _ = scenario
    gateways.balance = D(10)
    started = Event()
    resume = Event()
    place_order = gateways.place_order

    def blocked_order(*args):
        started.set()
        assert resume.wait(timeout=3)
        return place_order(*args)

    monkeypatch.setattr(gateways, "place_order", blocked_order)
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(execute.run, "payout")
        try:
            assert started.wait(timeout=3)
            assert execute.run("payout").state == S.QUOTED
            assert "recover_order" in gateways.logs
        finally:
            resume.set()
        assert first.result(timeout=3).outcome == S.COMPLETED
    assert gateways.logs.count("place_order") == 1


def test_retry_cannot_create_new_withdrawal_after_provider_key_retention(scenario):
    execute, _, gateways, clock, _ = scenario
    gateways.timeout = "withdrawal"
    with pytest.raises(TimeoutError):
        execute.run("payout")
    clock.time += timedelta(hours=24)
    with pytest.raises(RuntimeError, match="reconciliation"):
        execute.run("payout")
    assert gateways.logs.count("withdrawal") == 1


def test_expired_unknown_payment_waits_for_stellar_reconciliation(scenario):
    execute, repo, gateways, clock, _ = scenario
    gateways.balance = D(10)
    gateways.timeout = "signed-payment"
    with pytest.raises(TimeoutError):
        execute.run("payout")
    saved = repo.get("payout")
    clock.time = saved.order.expires_at
    gateways.unindexed.add(saved.payment.tx_hash)
    assert execute.run("payout") == saved
    assert gateways.logs.count("signed-payment") == 1
    assert "prepare_remainder" not in gateways.logs

    gateways.unindexed.clear()
    assert execute.run("payout").outcome == S.COMPLETED
    assert gateways.logs.count("signed-payment") == 1
    assert gateways.balance == 0


def test_confirmed_ledger_expiry_returns_full_funding(scenario):
    execute, _, gateways, clock, _ = scenario
    gateways.balance = D(10)
    for _ in range(6):
        signed = execute.step("payout")
    assert signed.state == S.SIGNED
    clock.time = signed.order.expires_at
    assert execute.run("payout") == signed
    gateways.transactions[signed.payment.tx_hash] = LedgerStatus.EXPIRED
    payout = execute.run("payout")
    assert payout.outcome == S.EXPIRED
    assert payout.state == S.REMAINDER_RETURNED
    assert "signed-payment" not in gateways.logs
    assert gateways.envelopes["signed-remainder"][1] == D(10)


@pytest.mark.parametrize("reject_on_sign", [False, True])
def test_guard_rejection_fails_and_refunds_without_payment(scenario, reject_on_sign):
    execute, _, gateways, _, _ = scenario
    gateways.balance = D(10)
    gateways.guard_ok = reject_on_sign
    gateways.reject_on_sign = reject_on_sign
    payout = execute.run("payout")
    assert payout.state == S.REMAINDER_RETURNED
    assert payout.outcome == S.FAILED
    assert "memo" in payout.failure_reason
    if not reject_on_sign:
        assert "sign_if_valid" not in gateways.logs
    assert "signed-payment" not in gateways.logs
    assert gateways.envelopes["signed-remainder"][1] == D(10)


def test_gaian_order_may_not_increase_amount_above_approved_quote(scenario):
    execute, _, gateways, _, _ = scenario
    gateways.balance = D(10)
    gateways.order_price = D("10.0000001")
    payout = execute.run("payout")
    assert payout.outcome == S.FAILED
    assert "settlement amount" in payout.failure_reason
    assert "sign_if_valid" not in gateways.logs
    assert gateways.balance == 0


def test_policy_denial_fails_without_sweeping_unrelated_funds(scenario):
    execute, _, gateways, _, _ = scenario
    gateways.balance = D(5)
    gateways.policy_denied = True
    payout = execute.run("payout")
    assert payout.outcome == S.FAILED
    assert payout.state == S.REMAINDER_RETURNED
    assert "policy" in payout.failure_reason
    assert not gateways.quotes and not gateways.transactions
    assert gateways.balance == D(5)


@pytest.mark.parametrize(
    "gaian,outcome", [(GaianStatus.FAILED, S.FAILED), (GaianStatus.EXPIRED, S.EXPIRED)]
)
def test_bank_failure_refunds_only_unspent_usdc(scenario, gaian, outcome):
    execute, _, gateways, _, _ = scenario
    gateways.balance = D(12)
    gateways.payout_status = gaian
    payout = execute.run("payout")
    assert payout.outcome == outcome
    assert payout.state == S.REMAINDER_RETURNED
    assert gateways.envelopes["signed-remainder"][1] == D(2)
    assert gateways.balance == D(2)


@pytest.mark.parametrize("status", ["processing", "verified"])
def test_stellar_confirmed_can_wait_for_gaian(scenario, status):
    execute, _, gateways, _, events = scenario
    gateways.balance = D(10)
    gateways.payout_status = GaianStatus(status)
    payout = execute.run("payout")
    assert payout.state == S.GAIAN_VERIFIED
    assert payout.outcome is None
    assert payout.stellar_status == StellarStatus.CONFIRMED
    assert payout.gaian_status == events[-1].gaian_status == gateways.payout_status
    assert "prepare_remainder" not in gateways.logs
    gateways.status = replace(gateways.status, status=GaianStatus.COMPLETED)
    assert execute.run("payout").outcome == S.COMPLETED
    assert gateways.logs.count("verify") == 1


def test_verified_order_with_matching_hash_needs_no_second_verify(scenario):
    execute, _, gateways, _, _ = scenario
    gateways.balance = D(10)
    for _ in range(7):
        payout = execute.step("payout")
    assert payout.state == S.SUBMITTED
    gateways.status = OrderStatus(GaianStatus.VERIFIED, "payment-hash")

    payout = execute.run("payout")

    assert payout.state == S.GAIAN_VERIFIED
    assert payout.gaian_status == GaianStatus.VERIFIED
    assert "verify" not in gateways.logs


def test_order_expires_before_signing(scenario):
    execute, _, gateways, clock, _ = scenario
    gateways.balance = D(10)
    for _ in range(4):
        payout = execute.step("payout")
    assert payout.state == S.ORDERED
    clock.time = payout.order.expires_at
    assert execute.run("payout").outcome == S.EXPIRED
    assert "sign_if_valid" not in gateways.logs
    assert "signed-payment" not in gateways.logs
