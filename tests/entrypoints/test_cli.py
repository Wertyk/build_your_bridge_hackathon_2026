import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, nullcontext
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from threading import Event, Lock
from time import monotonic, sleep
from uuid import NAMESPACE_URL, uuid5

import cv2
import httpx
import pytest
from fastapi.testclient import TestClient
from stellar_sdk import Account, Asset, Keypair, Network, TransactionBuilder
from typer.testing import CliRunner

from countersign import bootstrap
from countersign.adapters.sqlite.payout_repository import SQLitePayoutRepository
from countersign.application.cancel_payout import CancelPayout
from countersign.application.execute_payout import ExecutePayout
from countersign.bootstrap import CliServices, build_payout_runner
from countersign.domain.batch import Batch, InvoiceRecord
from countersign.domain.payout import (
    GaianStatus,
    LedgerStatus,
    Order,
    OrderStatus,
    Payout,
    PayoutRail,
    PayoutState,
    Quote,
    SignedTransaction,
    StellarStatus,
    Withdrawal,
    WithdrawalRef,
    WithdrawalStatus,
)
from countersign.domain.qr import generate_vietqr, parse_qr
from countersign.domain.vop import BankDetails, Supplier, verify_payee
from countersign.domain.xdr_guard import GuardResult
from countersign.entrypoints.app import create_app
from countersign.entrypoints.cli import app
from countersign.entrypoints.settings import Settings

NOW = datetime(2026, 12, 10, tzinfo=UTC)
EXPIRY = NOW + timedelta(minutes=2)
SUPPLIER = "Maviren Portafeli"
QR = generate_vietqr(bank_bin="970407", account_number="00123456", amount=Decimal(79000))
REENCODED_QR = generate_vietqr(
    bank_bin="970407", account_number="00123456", amount=Decimal("79000.00"), merchant_name="Shop"
)
FUNDING_HASH = "a" * 64
PAYMENT_HASH = "b" * 64
ORDER_ID = "order-from-replay"
RAIL = PayoutRail("vault", "treasury", "test network", "issuer")


class Replay:
    def __init__(self):
        self.calls = []
        self.bank_name = SUPPLIER
        self.registered = True
        self.withdrawal_state = WithdrawalStatus.SUCCESS
        self.submitted = False
        self.verified = False

    def verify_payee(self, qr, supplier):
        self.calls.append("verify_payee")
        assert supplier == SUPPLIER
        parsed = parse_qr(qr)
        _, details = self.parse_qr(qr)
        suppliers = [Supplier(SUPPLIER, (details,))] if self.registered else []
        result = verify_payee(
            invoice_name=supplier,
            bank_name=self.bank_name,
            bank_details=details,
            suppliers=suppliers,
            invoice_hash="test-invoice",
            seen_invoice_hashes=set(),
        )
        return parsed, result

    def parse_qr(self, qr):
        parsed = parse_qr(qr)
        return self.bank_name, BankDetails(parsed.bank_bin, parsed.account_number)

    def now(self):
        return NOW

    def request_withdrawal(self, ceiling, destination, idempotency_key):
        assert (ceiling, destination) == (Decimal("3.0000001"), RAIL.vault_address)
        assert idempotency_key
        self.calls.append("withdrawal")
        return WithdrawalRef("withdrawal-from-replay")

    def withdrawal_status(self, ref):
        assert ref == WithdrawalRef("withdrawal-from-replay")
        tx_hash = FUNDING_HASH if self.withdrawal_state == WithdrawalStatus.SUCCESS else None
        return Withdrawal(self.withdrawal_state, tx_hash)

    def usdc_balance(self, address):
        assert address == RAIL.vault_address
        return Decimal("3.0000001")

    def quote(self, qr, fiat_amount, fiat_currency):
        parsed = parse_qr(qr)
        assert (parsed.amount, fiat_amount, fiat_currency) == (
            Decimal(79000),
            Decimal(79000),
            "VND",
        )
        self.calls.append("quote")
        return Quote(
            "quote-from-replay",
            Decimal("3.0000001"),
            fiat_amount,
            fiat_currency,
            EXPIRY,
            recipient=BankDetails("970407", "00123456"),
        )

    def place_order(self, quote_id, payer_address, idempotency_key):
        assert (quote_id, payer_address) == ("quote-from-replay", RAIL.vault_address)
        assert idempotency_key
        self.calls.append("order")
        return Order(ORDER_ID, "gaian", "memo", "unsigned-xdr", EXPIRY, Decimal("3.0000001"))

    def check_xdr(self, encoded_xdr, expected):
        assert (encoded_xdr, expected.destination) == ("unsigned-xdr", "gaian")
        self.calls.append("check_xdr")
        return GuardResult(())

    def sign_if_valid(self, encoded_xdr, expected):
        assert (encoded_xdr, expected.amount) == ("unsigned-xdr", Decimal("3.0000001"))
        self.calls.append("sign")
        return SignedTransaction("signed-xdr", PAYMENT_HASH, EXPIRY)

    def find_transaction(self, tx_hash, *, expires_at=None):
        assert (tx_hash, expires_at) == (PAYMENT_HASH, EXPIRY)
        return LedgerStatus.CONFIRMED if self.submitted else LedgerStatus.NOT_FOUND

    def submit(self, signed_xdr):
        assert signed_xdr == "signed-xdr"
        self.calls.append("submit")
        self.submitted = True
        return PAYMENT_HASH

    def verify(self, order_id, tx_hash):
        assert (order_id, tx_hash) == (ORDER_ID, PAYMENT_HASH)
        self.calls.append("gaian_verify")
        self.verified = True

    def order_status(self, order_id):
        assert order_id == ORDER_ID
        if self.verified:
            return OrderStatus(GaianStatus.COMPLETED, PAYMENT_HASH)
        return OrderStatus(GaianStatus.AWAITING_DEPOSIT)


@pytest.fixture
def wired_cli(tmp_path):
    replay = Replay()
    repository = SQLitePayoutRepository(tmp_path / "payouts.sqlite")
    runner = build_payout_runner(repository, replay, replay, replay, replay, RAIL)
    return replay, CliServices(replay.verify_payee, runner), repository


def pay(services, qr=QR, *options, ceiling="3.0000001"):
    return CliRunner().invoke(
        app,
        ["pay", qr, "--ceiling-usdc", ceiling, "--supplier-name", SUPPLIER, *options],
        obj=services,
    )


@pytest.mark.parametrize("input_kind", ["inline", "at-file", "path"])
def test_pay_runs_verified_payout_and_prints_timeline(wired_cli, tmp_path, input_kind):
    replay, services, repository = wired_cli
    path = tmp_path / "supplier qr.txt"
    path.write_text(QR + "\n", encoding="utf-8")
    qr = {"inline": QR, "at-file": f"@{path}", "path": str(path)}[input_kind]

    result = pay(services, qr)

    assert result.exit_code == 0, result.output
    assert replay.calls == [
        "verify_payee",
        "withdrawal",
        "quote",
        "order",
        "check_xdr",
        "sign",
        "submit",
        "gaian_verify",
    ]
    (payout,) = repository.list()
    assert payout.recipient == BankDetails("970407", "00123456")
    funding = next(
        line for line in result.output.splitlines() if line.startswith("step=vault_funded")
    )
    assert f"fundingTxHash={FUNDING_HASH}" in funding
    assert "step=submitted Stellar=confirmed Gaian=awaiting_deposit" in result.output
    assert "step=remainder_returned Stellar=confirmed Gaian=completed" in result.output
    assert f"withdrawalTxHash={FUNDING_HASH}" in result.output
    assert f"paymentTxHash={PAYMENT_HASH}" in result.output
    assert f"orderId={ORDER_ID}" in result.output
    for private in (QR, "unsigned-xdr", "signed-xdr", "00123456", SUPPLIER):
        assert private not in result.output


@pytest.mark.parametrize("after_submit", [False, True])
def test_pay_prints_final_stellar_failure(wired_cli, monkeypatch, after_submit):
    replay, services, repository = wired_cli
    remainder = SignedTransaction("signed-remainder", "remainder-hash")

    def find_transaction(tx_hash, *, expires_at=None):
        if tx_hash == remainder.tx_hash:
            return LedgerStatus.CONFIRMED
        assert tx_hash == PAYMENT_HASH
        if after_submit and not replay.submitted:
            return LedgerStatus.NOT_FOUND
        return LedgerStatus.FAILED

    monkeypatch.setattr(replay, "find_transaction", find_transaction)
    monkeypatch.setattr(replay, "prepare_remainder", lambda *_: remainder, raising=False)

    result = pay(services)

    assert result.exit_code == 1
    assert ("submit" in replay.calls) == after_submit
    assert "gaian_verify" not in replay.calls
    assert (
        f"step=failed Stellar=failed Gaian=awaiting_deposit paymentTxHash={PAYMENT_HASH}"
        in result.output
    )
    assert (
        "step=remainder_returned Stellar=failed Gaian=awaiting_deposit remainderTxHash=remainder-hash"
        in result.output
    )
    assert "result step=remainder_returned Stellar=failed Gaian=awaiting_deposit" in result.output
    (saved,) = repository.list()
    assert saved.stellar_status is StellarStatus.FAILED
    assert saved.gaian_status is GaianStatus.AWAITING_DEPOSIT


def test_dry_run_only_verifies_and_prints_plan(wired_cli):
    replay, services, repository = wired_cli

    result = pay(services, QR, "--dry-run")

    assert result.exit_code == 0, result.output
    assert replay.calls == ["verify_payee"]
    assert repository.list() == []
    assert "VoP=Match" in result.output
    assert "dry-run" in result.output
    assert "step=withdrawal_requested" in result.output
    assert "step=submitted" in result.output
    assert "orderId=" not in result.output


@pytest.mark.parametrize("dry_run", [False, True])
def test_blocking_vop_fails_before_any_money_step(wired_cli, dry_run):
    replay, services, repository = wired_cli
    replay.bank_name = "Unrelated Beneficiary"

    result = pay(services, QR, *(["--dry-run"] if dry_run else []))

    assert result.exit_code != 0
    assert "VoP=No match" in result.output
    assert replay.calls == ["verify_payee"]
    assert repository.list() == []


def test_new_payee_cannot_pay_without_second_approval(wired_cli):
    replay, services, repository = wired_cli
    replay.registered = False

    result = pay(services)

    assert result.exit_code != 0
    assert "VoP=New payee" in result.output
    assert "requires 2 approvals" in result.output
    assert replay.calls == ["verify_payee"]
    assert repository.list() == []


def test_verify_reads_fixture_without_running_payout(wired_cli, tmp_path):
    replay, services, repository = wired_cli
    path = tmp_path / "supplier.txt"
    path.write_text(QR, encoding="utf-8")

    result = CliRunner().invoke(
        app, ["verify", f"@{path}", "--supplier-name", SUPPLIER], obj=services
    )

    assert result.exit_code == 0, result.output
    assert "VoP=Match" in result.output
    assert replay.calls == ["verify_payee"]
    assert repository.list() == []


def test_pending_payout_resumes_without_second_withdrawal(wired_cli):
    replay, services, repository = wired_cli
    replay.withdrawal_state = WithdrawalStatus.PENDING_APPROVAL

    pending = pay(services)
    replay.withdrawal_state = WithdrawalStatus.SUCCESS
    completed = pay(services)

    assert pending.exit_code == completed.exit_code == 0
    assert "step=withdrawal_requested Stellar=none Gaian=none" in pending.output
    assert "step=remainder_returned Stellar=confirmed Gaian=completed" in completed.output
    assert replay.calls.count("withdrawal") == 1
    assert replay.calls.count("submit") == 1
    assert len(repository.list()) == 1


def test_changed_ceiling_cannot_restart_a_pending_payout(wired_cli):
    replay, services, repository = wired_cli
    replay.withdrawal_state = WithdrawalStatus.PENDING_APPROVAL
    assert pay(services).exit_code == 0
    replay.calls.clear()

    result = pay(services, ceiling="4")

    assert result.exit_code != 0
    assert "Payout terms conflict" in result.output
    assert replay.calls == ["verify_payee"]
    [saved] = repository.list()
    assert saved.approved_ceiling == Decimal("3.0000001")


def test_saved_payout_cannot_resume_with_different_verified_recipient(wired_cli):
    replay, services, repository = wired_cli
    replay.withdrawal_state = WithdrawalStatus.PENDING_APPROVAL
    assert pay(services).exit_code == 0
    (saved,) = repository.list()

    def changed_verification(qr, supplier):
        parsed, verification = services.verify_payee(qr, supplier)
        return parsed, replace(verification, bank_details=BankDetails("970407", "00987654"))

    result = pay(replace(services, verify_payee=changed_verification))

    assert result.exit_code == 1
    assert "Payout terms conflict" in result.output
    assert repository.list() == [saved]


@pytest.mark.parametrize("ceiling", ["0", "NaN", "-1", "1.00000001", "foo"])
def test_invalid_ceiling_is_rejected_before_provider_calls(wired_cli, ceiling):
    replay, services, repository = wired_cli

    result = pay(services, ceiling=ceiling)

    assert result.exit_code != 0
    assert "--ceiling-usdc must be a positive USDC amount" in result.output
    assert replay.calls == []
    assert repository.list() == []


@pytest.mark.parametrize("stage", ["verify", "payout"])
def test_provider_exceptions_do_not_expose_sensitive_values(wired_cli, stage):
    _, services, _ = wired_cli
    private = "synthetic-confidential-provider-response"

    def raise_private(*args):
        raise RuntimeError(private)

    if stage == "verify":
        services = CliServices(raise_private, services.run_payout)
    else:
        services = CliServices(services.verify_payee, raise_private)
    result = pay(services)

    assert result.exit_code != 0
    assert private not in result.output
    assert QR not in result.output


GAIAN = "https://sandbox.gaian.network/api/v2"
FYSTACK = "https://api.enterprise-sandbox.fystack.io/api/v1/wallets/test-wallet"
HORIZON = "https://horizon-testnet.stellar.org"


@pytest.fixture
def configured_environment(monkeypatch, tmp_path):
    vault, treasury, issuer = (Keypair.random() for _ in range(3))
    db = tmp_path / "payouts.sqlite"
    registry = tmp_path / "registry.json"
    registry.write_text(
        json.dumps(
            {
                "suppliers": [
                    {
                        "name": SUPPLIER,
                        "accounts": [
                            {"bank_bin": "970407", "account_number": "00123456"},
                        ],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    env = {
        "GAIAN_USER_ID": "test-user",
        "REGISTRY_PATH": str(registry),
        "FYSTACK_WORKSPACE_ID": "test-workspace",
        "FYSTACK_WALLET_ID": "test-wallet",
        "STELLAR_NETWORK": "testnet",
        "VAULT_PUBLIC": vault.public_key,
        "TREASURY_ADDRESS": treasury.public_key,
        "USDC_ISSUER": issuer.public_key,
        "DB_PATH": str(db),
    }
    for field in ("GAIAN_API_KEY", "GAIAN_SECRET", "FYSTACK_API_KEY", "FYSTACK_API_SECRET"):
        env[field] = f"test-value-for-{field.lower()}"
    env["VAULT_SECRET"] = vault.secret
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    return env, db


def bank_lookup(respx_mock, name):
    return respx_mock.post(f"{GAIAN}/parseQr").respond(
        json={
            "data": {
                "isValid": True,
                "accountNumber": "00123456",
                "bankBin": "970407",
                "beneficiaryName": name,
            }
        }
    )


@pytest.mark.parametrize("command", ["verify", "pay", "dry-run"])
def test_replay_stops_cli_before_client_creation(configured_environment, monkeypatch, command):
    _, db = configured_environment
    monkeypatch.setenv("COUNTERSIGN_MODE", "replay")
    calls = []

    def unexpected_call(*args, **kwargs):
        calls.append("provider")
        pytest.fail("replay opened a provider or attempted a payment")

    for constructor in ("GaianClient", "FystackClient", "StellarClient"):
        monkeypatch.setattr(bootstrap, constructor, unexpected_call)
    monkeypatch.setattr(bootstrap.httpx, "Client", unexpected_call)
    monkeypatch.setattr(bootstrap.FystackCustodyGateway, "request_withdrawal", unexpected_call)
    monkeypatch.setattr(bootstrap.StellarLedgerGateway, "sign_if_valid", unexpected_call)
    monkeypatch.setattr(bootstrap.StellarLedgerGateway, "submit", unexpected_call)

    if command == "verify":
        result = CliRunner().invoke(app, ["verify", QR, "--supplier-name", SUPPLIER])
    else:
        result = pay(None, QR, *(["--dry-run"] if command == "dry-run" else []))

    assert result.exit_code == 2, result.output
    assert "Replay mode is read-only. Set COUNTERSIGN_MODE=live to verify or pay." in result.output
    assert calls == []
    assert not db.exists()


@pytest.fixture
def shared_entrypoints(configured_environment, monkeypatch):
    _, db = configured_environment
    gateway = Replay()
    fystack = IdempotentFystackClient()
    monkeypatch.setenv("COUNTERSIGN_MODE", "live")
    monkeypatch.setenv("OPERATOR_TOKENS", "Alice:demo-alice")
    monkeypatch.setattr(bootstrap, "GaianClient", lambda *_: nullcontext())
    monkeypatch.setattr(bootstrap, "FystackClient", lambda *_: nullcontext(fystack))
    monkeypatch.setattr(bootstrap, "GaianOffRampGateway", lambda *_, **__: gateway)
    monkeypatch.setattr(bootstrap, "_build_stellar_rail", lambda *_: (RAIL, gateway))
    monkeypatch.setattr(bootstrap, "_SystemClock", lambda: gateway)

    http = create_app(Settings())
    with TestClient(http) as client:
        yield client, http.state.api_services, gateway, fystack, SQLitePayoutRepository(db)


class IdempotentFystackClient:
    def __init__(self):
        self.request_keys = []
        self.withdrawals = {}
        self.status = WithdrawalStatus.SUCCESS
        self._lock = Lock()

    def request_withdrawal(
        self, wallet_id, *, asset_id, amount, recipient_address, idempotency_key
    ):
        assert (wallet_id, amount, recipient_address) == (
            "test-wallet",
            "3.0000001",
            RAIL.vault_address,
        )
        with self._lock:
            self.request_keys.append(idempotency_key)
            if idempotency_key not in self.withdrawals:
                self.withdrawals[idempotency_key] = {
                    "id": f"withdrawal-{len(self.withdrawals) + 1}",
                    "wallet_id": wallet_id,
                    "asset_id": asset_id,
                    "recipient_address": recipient_address,
                }
            return self.withdrawals[idempotency_key]

    def get_withdrawal_status(self, wallet_id, withdrawal_id):
        with self._lock:
            withdrawal = next(
                row for row in self.withdrawals.values() if row["id"] == withdrawal_id
            )
        assert withdrawal["wallet_id"] == wallet_id
        transaction = {"tx_hash": FUNDING_HASH} if self.status == WithdrawalStatus.SUCCESS else None
        return {**withdrawal, "status": self.status.value, "transaction": transaction}


def fystack_withdrawal_key(key):
    return str(uuid5(NAMESPACE_URL, f"urn:countersign:fystack-withdrawal:{key}"))


def store_approved_batch(services):
    parsed = parse_qr(QR)
    recipient = BankDetails(parsed.bank_bin, parsed.account_number)
    invoice = InvoiceRecord(
        "demo-batch",
        sha256(QR.encode()).hexdigest(),
        "INV-1",
        SUPPLIER,
        QR,
        parsed.amount,
        parsed.currency_alpha,
        NOW,
        verify_payee(
            invoice_name=SUPPLIER,
            bank_name=SUPPLIER,
            bank_details=recipient,
            suppliers=[Supplier(SUPPLIER, (recipient,))],
            invoice_hash="test-invoice",
            seen_invoice_hashes=set(),
        ),
    )
    quote = Quote("approval-quote", Decimal("3.0000001"), parsed.amount, "VND", EXPIRY, recipient)
    batch = Batch(invoice.id, (invoice.id,), 1, (quote,), quote.usdc_amount, (("Alice", NOW),))
    assert services.invoices.add(invoice)
    assert services.batches.add(batch)


def start_http_payout(client):
    response = client.post(
        "/api/batches/demo-batch/payout",
        headers={"Authorization": "Bearer demo-alice", "X-Idempotency-Key": "demo-request"},
    )
    assert response.status_code == 200, response.text
    return response.json()["id"]


def test_cli_verification_uses_invoices_from_http_database(shared_entrypoints):
    _, services, _, fystack, repository = shared_entrypoints
    store_approved_batch(services)

    result = pay(None, REENCODED_QR)

    assert result.exit_code == 1, result.output
    assert "VoP=Duplicate invoice" in result.output
    assert repository.list() == []
    assert fystack.request_keys == []


@pytest.mark.parametrize(
    ("purpose", "outcome", "cli_outcome", "approvals"),
    [
        ("Updated reference", "POSSIBLE_DUPLICATE", "Possible duplicate", 2),
        (None, "DUPLICATE_INVOICE", "Duplicate invoice", 0),
    ],
    ids=["changed-purpose", "exact-repeat"],
)
def test_standalone_cli_payout_is_seen_by_http_intake_and_cli_verify(
    shared_entrypoints, purpose, outcome, cli_outcome, approvals
):
    client, services, _, fystack, repository = shared_entrypoints
    result = pay(None)
    assert result.exit_code == 0, result.output
    (saved,) = repository.list()
    assert saved.batch_id is None and saved.outcome == PayoutState.COMPLETED
    assert services.invoices.list() == []

    qr = _invoice_qr(purpose)
    verified = CliRunner().invoke(app, ["verify", qr, "--supplier-name", SUPPLIER])
    invoice = _upload_qr(client, qr)

    vop = invoice["vop"]
    assert (vop["outcome"], vop["requiredApprovals"], vop["blocked"]) == (
        outcome,
        approvals,
        approvals == 0,
    )
    assert f"VoP={cli_outcome} requiredApprovals={approvals}" in verified.output
    assert verified.exit_code == int(approvals == 0), verified.output
    if purpose is not None:
        _assert_payout_warning(invoice, PAYMENT_HASH)
    else:
        assert "VoP blocked this payout." in verified.output
        assert invoice["duplicateWarning"] is None
    assert fystack.request_keys == [fystack_withdrawal_key(saved.idempotency_key)]


def _invoice_qr(purpose):
    return generate_vietqr(
        bank_bin="970407", account_number="00123456", amount=Decimal(79000), purpose=purpose
    )


def _upload_qr(client, qr=QR):
    symbol = cv2.QRCodeEncoder_create().encode(qr)
    pixels = cv2.resize(symbol, None, fx=6, fy=6, interpolation=cv2.INTER_NEAREST)
    success, png = cv2.imencode(".png", pixels)
    assert success
    uploaded = client.post(
        "/api/invoices",
        files={"file": ("invoice.png", png.tobytes(), "image/png")},
        data={"supplierName": SUPPLIER},
        headers={"Authorization": "Bearer demo-alice"},
    )
    assert uploaded.status_code == 201, uploaded.text
    return uploaded.json()


def _assert_payout_warning(invoice, tx_hash):
    assert "/api/invoices/payout:" not in json.dumps(invoice)
    assert invoice["duplicateWarning"] == {
        "reason": "Same bank account and amount as an earlier payout made from the command line.",
        "invoiceUrl": None,
        "paymentTxHash": tx_hash,
    }


@pytest.mark.parametrize("source", ["http", "cli"])
@pytest.mark.parametrize("same_identity", [False, True], ids=["changed-purpose", "same-identity"])
def test_cli_rechecks_duplicates_after_bank_lookup(
    shared_entrypoints, monkeypatch, source, same_identity
):
    client, _, gateway, fystack, repository = shared_entrypoints
    parse = gateway.parse_qr
    competing_qr = REENCODED_QR if same_identity else _invoice_qr("Different invoice")
    competing_payouts = []
    provider_calls = []
    withdrawals = []

    def parse_with_competing_write(qr):
        monkeypatch.setattr(gateway, "parse_qr", parse)
        if source == "http":
            assert _upload_qr(client, competing_qr)["vop"]["outcome"] == "MATCH"
        else:
            competing = pay(bootstrap.build_cli_services(), competing_qr)
            assert competing.exit_code == 0, competing.output
        competing_payouts.extend(repository.list())
        provider_calls.extend(gateway.calls)
        withdrawals.extend(fystack.request_keys)
        return parse(qr)

    monkeypatch.setattr(gateway, "parse_qr", parse_with_competing_write)
    result = pay(bootstrap.build_cli_services())

    assert "VoP=Match requiredApprovals=1" in result.output
    assert competing_payouts or source == "http"
    if same_identity and source == "cli":
        assert result.exit_code == 0, result.output
        assert f"resuming payout {competing_payouts[0].id}" in result.output
    else:
        assert result.exit_code == 1, result.output
        expected = (
            "VoP blocked this payout." if same_identity else "This payout requires 2 approvals."
        )
        assert expected in result.output
    assert repository.list() == competing_payouts
    assert gateway.calls == provider_calls
    assert fystack.request_keys == withdrawals


class FundedReplay(Replay):
    def __init__(self):
        super().__init__()
        self.quote_amount = Decimal("3.0000001")
        self.balance = Decimal(0)
        self.returned_amounts = []
        self.order_end = None
        self.refund_check_fails = False
        self.refund_confirmed = False
        self.confirm_refund = True
        self.lookup_count = 0

    def parse_qr(self, qr):
        self.lookup_count += 1
        return super().parse_qr(qr)

    def request_withdrawal(self, ceiling, destination, idempotency_key):
        assert destination == RAIL.vault_address and idempotency_key
        assert self.balance == 0
        self.balance = ceiling
        self.refund_confirmed = False
        self.calls.append("withdrawal")
        return WithdrawalRef("withdrawal-from-replay")

    def usdc_balance(self, address):
        assert address == RAIL.vault_address
        return self.balance

    def quote(self, *args):
        return replace(super().quote(*args), usdc_amount=self.quote_amount)

    def place_order(self, *args):
        order = replace(super().place_order(*args), settlement_amount=self.quote_amount)
        if self.order_end == PayoutState.FAILED:
            return replace(order, status=GaianStatus.FAILED)
        if self.order_end == PayoutState.EXPIRED:
            return replace(order, expires_at=NOW)
        return order

    def sign_if_valid(self, encoded_xdr, expected):
        assert (encoded_xdr, expected.amount) == ("unsigned-xdr", self.quote_amount)
        self.calls.append("sign")
        return SignedTransaction("signed-xdr", PAYMENT_HASH, EXPIRY)

    def prepare_remainder(self, amount, address):
        assert address == RAIL.treasury_address
        assert amount == self.balance and amount > 0
        return SignedTransaction("signed-remainder", "remainder-hash", EXPIRY)

    def find_transaction(self, tx_hash, *, expires_at=None):
        if tx_hash != "remainder-hash":
            return super().find_transaction(tx_hash, expires_at=expires_at)
        if self.refund_check_fails:
            self.refund_check_fails = False
            raise ConnectionError("Horizon is unavailable")
        return LedgerStatus.CONFIRMED if self.refund_confirmed else LedgerStatus.NOT_FOUND

    def submit(self, signed_xdr):
        if signed_xdr != "signed-remainder":
            self.balance -= self.quote_amount
            return super().submit(signed_xdr)
        if self.confirm_refund:
            self.returned_amounts.append(self.balance)
            self.balance = Decimal(0)
            self.refund_confirmed = True
        return "remainder-hash"

    def publish(self, *_):
        pass


@pytest.fixture
def funded_cli(configured_environment, monkeypatch):
    _, db = configured_environment
    gateway = FundedReplay()
    monkeypatch.setattr(bootstrap, "GaianClient", lambda *_: nullcontext())
    monkeypatch.setattr(bootstrap, "FystackClient", lambda *_: nullcontext())
    monkeypatch.setattr(bootstrap, "GaianOffRampGateway", lambda *_, **__: gateway)
    monkeypatch.setattr(bootstrap, "_HttpFystackCustodyGateway", lambda *_, **__: gateway)
    monkeypatch.setattr(bootstrap, "_build_stellar_rail", lambda *_: (RAIL, gateway))
    monkeypatch.setattr(bootstrap, "_SystemClock", lambda: gateway)
    return gateway, SQLitePayoutRepository(db)


def _hold_for_reapproval(gateway, repository, *, payout_id="old-cli", batch_id=None):
    approved = Payout(
        id=payout_id,
        idempotency_key=f"request-{payout_id}",
        qr=QR,
        fiat_amount=Decimal(79000),
        fiat_currency="VND",
        approved_ceiling=Decimal("3.0000001"),
        recipient=BankDetails("970407", "00123456"),
        verified_name=SUPPLIER,
        batch_id=batch_id,
    )
    repository.save(approved)
    executor = ExecutePayout(repository, gateway, gateway, gateway, gateway, gateway, RAIL)
    held = executor.run(approved.id)
    assert held.state == PayoutState.NEEDS_REAPPROVAL
    assert gateway.balance == held.approved_ceiling
    return held, executor


@pytest.mark.parametrize(
    "outcome", [PayoutState.FAILED, PayoutState.EXPIRED, PayoutState.CANCELLED]
)
def test_cli_finishes_interrupted_refund_before_starting_a_new_attempt(funded_cli, outcome):
    gateway, repository = funded_cli
    gateway.refund_check_fails = True
    if outcome == PayoutState.CANCELLED:
        gateway.quote_amount = Decimal(4)
        held, executor = _hold_for_reapproval(gateway, repository)
        CancelPayout(repository, gateway)(held.id, "operator", held.reapproval_round, held.quote.id)
        with pytest.raises(ConnectionError):
            executor.run(held.id)
    else:
        gateway.order_end = outcome
        interrupted = pay(bootstrap.build_cli_services())
        assert interrupted.exit_code == 1, interrupted.output
        assert "return is still pending" in interrupted.output
    (saved,) = repository.list()
    assert saved.state == saved.outcome == outcome
    assert saved.active_vault == RAIL.vault_address
    assert gateway.balance == saved.approved_ceiling
    assert saved.remainder is not None
    previous_lookups = gateway.lookup_count

    gateway.order_end = None
    gateway.quote_amount = Decimal("3.0000001")
    closed = pay(bootstrap.build_cli_services(), REENCODED_QR, ceiling="4")
    assert closed.exit_code == 1, closed.output
    assert "result step=remainder_returned Stellar=none" in closed.output
    assert "Run the same command to start a new attempt." in closed.output
    assert gateway.lookup_count == previous_lookups
    assert gateway.calls.count("withdrawal") == 1
    assert "submit" not in gateway.calls
    (refunded,) = repository.list()
    assert refunded.id == saved.id and refunded.can_retry() and refunded.active_vault is None
    assert gateway.balance == 0 and gateway.returned_amounts == [saved.approved_ceiling]

    paid = pay(bootstrap.build_cli_services(), REENCODED_QR, ceiling="4")
    assert paid.exit_code == 0 and "VoP=Match" in paid.output, paid.output
    assert gateway.lookup_count == previous_lookups + 1
    assert gateway.calls.count("withdrawal") == 2
    assert gateway.calls.count("submit") == 1
    assert len(repository.list()) == 2


@pytest.mark.parametrize("existing_ceiling", [None, "3.0000001", "4"], ids=["fresh", "old", "new"])
def test_cli_cancels_and_refunds_a_quote_above_the_ceiling(funded_cli, existing_ceiling):
    gateway, repository = funded_cli
    gateway.quote_amount = Decimal("3.25")
    if existing_ceiling is not None:
        _hold_for_reapproval(gateway, repository)

    result = pay(bootstrap.build_cli_services(), ceiling=existing_ceiling or "3.0000001")

    assert result.exit_code == 1, result.output
    assert "3.25 USDC" in result.output and "3.0000001 USDC" in result.output
    assert "No order was created" in result.output
    assert "returned to the treasury" in result.output
    assert "higher --ceiling-usdc" in result.output
    assert "order" not in gateway.calls and "submit" not in gateway.calls
    (refunded,) = repository.list()
    assert refunded.state == PayoutState.REMAINDER_RETURNED and refunded.active_vault is None
    assert refunded.outcome == PayoutState.CANCELLED and refunded.cancellation.operator == "cli"
    assert refunded.order is None and refunded.order_request_key is None
    assert gateway.balance == 0 and gateway.returned_amounts == [refunded.approved_ceiling]

    retried = pay(bootstrap.build_cli_services(), ceiling="4")
    assert retried.exit_code == 0 and "VoP=Match" in retried.output, retried.output
    assert gateway.calls.count("submit") == 1


def test_cli_reports_pending_refund_and_resumes_it(funded_cli):
    gateway, repository = funded_cli
    gateway.quote_amount = Decimal(4)
    gateway.confirm_refund = False

    pending = pay(bootstrap.build_cli_services())

    assert pending.exit_code == 1, pending.output
    assert "return is still pending" in pending.output
    (saved,) = repository.list()
    assert saved.state == PayoutState.CANCELLED and saved.active_vault == RAIL.vault_address
    assert gateway.balance == saved.approved_ceiling
    assert "order" not in gateway.calls

    gateway.confirm_refund = True
    refunded = pay(bootstrap.build_cli_services(), ceiling="4")
    assert refunded.exit_code == 1 and "returned to the treasury" in refunded.output
    assert gateway.balance == 0
    assert repository.get(saved.id).active_vault is None
    assert gateway.calls.count("withdrawal") == 1


@pytest.mark.parametrize("owner", ["explicit-batch", "legacy-batch", "invoice"])
def test_cli_leaves_linked_payouts_waiting_for_reapproval(
    funded_cli, configured_environment, owner
):
    gateway, repository = funded_cli
    _, db = configured_environment
    gateway.quote_amount = Decimal(4)
    explicit_batch = "batch" if owner == "explicit-batch" else None
    held, _ = _hold_for_reapproval(
        gateway, repository, payout_id="demo-batch", batch_id=explicit_batch
    )
    invoices = bootstrap.SQLiteInvoiceRepository(db)
    batches = bootstrap.SQLiteBatchRepository(db)
    if owner == "legacy-batch":
        assert batches.add(Batch(held.id, ("invoice",), 1, (held.quote,), Decimal(4)))
    elif owner == "invoice":
        parsed, vop = bootstrap.build_cli_services().verify_payee(QR, SUPPLIER)
        assert invoices.add(
            InvoiceRecord(
                held.id,
                sha256(QR.encode()).hexdigest(),
                "INV",
                SUPPLIER,
                QR,
                parsed.amount,
                parsed.currency_alpha,
                NOW,
                vop,
            )
        )

    result = pay(bootstrap.build_cli_services())

    assert result.exit_code == 1 and "step=needs_reapproval" in result.output, result.output
    assert repository.list() == [held]
    assert gateway.balance == held.approved_ceiling
    assert not gateway.returned_amounts and "order" not in gateway.calls


@pytest.mark.parametrize("retry_via", ["cli", "http"])
def test_definitive_cli_nonpayment_releases_duplicate_history(shared_entrypoints, retry_via):
    client, _, gateway, fystack, repository = shared_entrypoints
    fystack.status = WithdrawalStatus.FAILED
    result = pay(None)
    assert result.exit_code == 1 and "VoP=Match" in result.output, result.output
    (failed,) = repository.list()
    assert failed.batch_id is None and failed.outcome == PayoutState.FAILED
    assert failed.can_retry() and failed.payment is None
    assert "submit" not in gateway.calls

    if retry_via == "http":
        invoice = _upload_qr(client)
        assert invoice["vop"]["outcome"] == "MATCH"
        assert not invoice["vop"]["blocked"]
        assert invoice["duplicateWarning"] is None
        assert repository.list() == [failed]
        return

    fystack.status = WithdrawalStatus.SUCCESS
    retried = pay(None)
    assert retried.exit_code == 0 and "VoP=Match" in retried.output, retried.output
    (completed,) = [payout for payout in repository.list() if payout.id != failed.id]
    assert completed.outcome == PayoutState.COMPLETED
    assert fystack.request_keys == [
        fystack_withdrawal_key(failed.idempotency_key),
        fystack_withdrawal_key(completed.idempotency_key),
    ]
    assert len(set(fystack.request_keys)) == 2
    assert gateway.calls.count("submit") == 1


@pytest.mark.parametrize(
    ("phase", "state", "outcome", "submissions"),
    [
        ("completed", PayoutState.REMAINDER_RETURNED, PayoutState.COMPLETED, 1),
        ("in-progress", PayoutState.WITHDRAWAL_REQUESTED, None, 0),
        ("unknown-stellar", PayoutState.SUBMITTED, None, 1),
    ],
    ids=["completed", "in-progress", "unknown-stellar"],
)
def test_reserved_cli_intent_resumes_and_blocks_http_upload(
    shared_entrypoints, monkeypatch, phase, state, outcome, submissions
):
    client, _, gateway, fystack, repository = shared_entrypoints
    if phase == "in-progress":
        fystack.status = WithdrawalStatus.PENDING_APPROVAL
    elif phase == "unknown-stellar":
        monkeypatch.setattr(gateway, "find_transaction", lambda *_, **__: LedgerStatus.NOT_FOUND)

    result = pay(None)
    assert result.exit_code == 0, result.output
    (saved,) = repository.list()
    assert (saved.state, saved.outcome) == (state, outcome)
    assert saved.batch_id is None and not saved.can_retry()

    repeated = pay(None)
    assert repeated.exit_code == 0, repeated.output
    assert f"resuming payout {saved.id}" in repeated.output
    assert repository.list() == [saved]
    assert fystack.request_keys == [fystack_withdrawal_key(saved.idempotency_key)]
    assert gateway.calls.count("submit") == submissions

    invoice = _upload_qr(client)
    assert (invoice["vop"]["outcome"], invoice["vop"]["blocked"]) == ("DUPLICATE_INVOICE", True)

    # A signed or submitted hash is not a payment until Stellar confirms it.
    similar = _upload_qr(client, _invoice_qr("Later reference"))
    assert similar["vop"]["outcome"] == "POSSIBLE_DUPLICATE"
    _assert_payout_warning(similar, PAYMENT_HASH if phase == "completed" else None)


def test_standalone_payout_warning_reads_current_payment_hash_from_legacy_record(
    shared_entrypoints, configured_environment
):
    client, _, _, fystack, repository = shared_entrypoints
    fystack.status = WithdrawalStatus.PENDING_APPROVAL
    assert pay(None).exit_code == 0
    (saved,) = repository.list()
    assert saved.payment is None

    invoice = _upload_qr(client, _invoice_qr("Later reference"))
    assert invoice["vop"]["outcome"] == "POSSIBLE_DUPLICATE"
    _assert_payout_warning(invoice, None)

    # A warning already persisted by TASK-53.1 used the same reference but included the ID in its reason.
    _, db = configured_environment
    with closing(sqlite3.connect(db)) as conn, conn:
        legacy = json.dumps(
            {
                "invoice_id": f"payout:{saved.id}",
                "reason": f"Same bank account and amount as earlier payout {saved.id}",
            }
        )
        conn.execute(
            "UPDATE invoices SET payload = json_set(CAST(payload AS TEXT), "
            "'$.vop.duplicate_warning', json(?)) WHERE id = ?",
            (legacy, invoice["id"]),
        )

    fystack.status = WithdrawalStatus.SUCCESS
    resumed = pay(None)
    assert resumed.exit_code == 0, resumed.output
    assert repository.get(saved.id).outcome == PayoutState.COMPLETED
    _assert_payout_warning(client.get(f"/api/invoices/{invoice['id']}").json(), PAYMENT_HASH)
    (listed,) = client.get("/api/invoices").json()
    _assert_payout_warning(listed, PAYMENT_HASH)


@pytest.mark.parametrize("cli_qr", [QR, REENCODED_QR], ids=["same-qr", "reencoded-qr"])
@pytest.mark.parametrize("first", ["cli", "http"])
def test_cli_and_http_resume_one_payment(shared_entrypoints, cli_qr, first, monkeypatch):
    client, services, gateway, fystack, repository = shared_entrypoints
    monkeypatch.setattr(bootstrap.ReflectorFxOracle, "usd_per_unit", lambda *_: None)
    if first == "cli":
        initial = pay(None, cli_qr)
        assert initial.exit_code == 0, initial.output
    store_approved_batch(services)
    payout_id = start_http_payout(client)
    deadline = monotonic() + 5
    while repository.get(payout_id).state != PayoutState.REMAINDER_RETURNED:
        assert monotonic() < deadline, "payout did not finish"
        sleep(0.01)

    repeated = pay(None, cli_qr)

    assert repeated.exit_code == 0, repeated.output
    assert f"resuming payout {payout_id}" in repeated.output
    (saved,) = repository.list()
    assert saved.id == payout_id
    assert saved.outcome == PayoutState.COMPLETED
    batch = client.get("/api/batches/demo-batch").json()
    assert (batch["payoutId"], batch["status"]) == (payout_id, "paid")
    response = client.get("/api/passports/demo-batch")
    assert response.status_code == 200
    assert response.json() == client.get(f"/api/passports/{payout_id}").json()
    assert response.json()["invoiceHash"] == services.invoices.get("demo-batch").invoice_hash
    assert fystack.request_keys == [fystack_withdrawal_key(saved.idempotency_key)]
    assert len(fystack.withdrawals) == 1
    assert gateway.calls.count("sign") == gateway.calls.count("submit") == 1


@pytest.mark.parametrize("cli_qr", [QR, REENCODED_QR], ids=["same-qr", "reencoded-qr"])
@pytest.mark.parametrize("first", ["cli", "http"])
def test_cli_and_http_overlap_during_withdrawal(shared_entrypoints, monkeypatch, cli_qr, first):
    client, services, gateway, fystack, repository = shared_entrypoints
    fystack.status = WithdrawalStatus.PENDING_APPROVAL
    first_withdrawal = Event()
    release_withdrawal = Event()
    second_request = Event()
    request = fystack.request_withdrawal

    def hold_first_withdrawal(*args, **kwargs):
        response = request(*args, **kwargs)
        if first_withdrawal.is_set():
            second_request.set()
        else:
            first_withdrawal.set()
            assert release_withdrawal.wait(5)
        return response

    monkeypatch.setattr(fystack, "request_withdrawal", hold_first_withdrawal)
    with ThreadPoolExecutor(max_workers=1) as pool:
        try:
            if first == "cli":
                cli = pool.submit(pay, None, cli_qr)
                assert first_withdrawal.wait(5)
                store_approved_batch(services)
                payout_id = start_http_payout(client)
            else:
                store_approved_batch(services)
                payout_id = start_http_payout(client)
                assert first_withdrawal.wait(5)
                cli = pool.submit(pay, None, cli_qr)
            assert second_request.wait(5)
        finally:
            release_withdrawal.set()
        result = cli.result(timeout=5)

    assert result.exit_code == 0, result.output
    (saved,) = repository.list()
    assert saved.id == payout_id
    assert saved.state == PayoutState.WITHDRAWAL_REQUESTED
    # Both entrypoints, and possibly the HTTP poller, resend the same idempotent request.
    assert set(fystack.request_keys) == {fystack_withdrawal_key(saved.idempotency_key)}
    assert len(fystack.request_keys) >= 2
    assert len(fystack.withdrawals) == 1
    assert saved.withdrawal_ref.id == next(iter(fystack.withdrawals.values()))["id"]
    assert "sign" not in gateway.calls and "submit" not in gateway.calls


def test_configured_pay_composes_real_adapters(configured_environment, respx_mock):
    env, db = configured_environment
    vault = env["VAULT_PUBLIC"]
    issuer = env["USDC_ISSUER"]
    recipient = Keypair.random().public_key
    expiry = datetime.now(UTC).replace(microsecond=0) + timedelta(minutes=2)
    order_xdr = (
        TransactionBuilder(Account(vault, 1), Network.TESTNET_NETWORK_PASSPHRASE, base_fee=100)
        .add_time_bounds(0, int(expiry.timestamp()))
        .add_text_memo("synthetic order")
        .append_payment_op(recipient, Asset("USDC", issuer), "3.0000001")
        .build()
    )
    payment_hash = order_xdr.hash_hex()
    lookup = bank_lookup(respx_mock, SUPPLIER)
    withdrawal = respx_mock.post(f"{FYSTACK}/request-withdrawal").respond(
        json={
            "id": "test-withdrawal",
            "recipient_address": vault,
        }
    )
    respx_mock.get(f"{FYSTACK}/withdrawals/test-withdrawal").respond(
        json={
            "id": "test-withdrawal",
            "status": "SUCCESS",
            "recipient_address": vault,
            "wallet_id": env["FYSTACK_WALLET_ID"],
            "asset_id": "e1f2a3b4-c5d6-4e7f-8a9b-0c1d2e3f4a5b",
            "transaction": {"tx_hash": FUNDING_HASH},
        }
    )
    respx_mock.get(f"{HORIZON}/accounts/{vault}").respond(
        json={
            "balances": [
                {
                    "asset_type": "credit_alphanum4",
                    "asset_code": "USDC",
                    "asset_issuer": issuer,
                    "balance": "3.0000001",
                    "limit": "100",
                    "is_authorized": True,
                }
            ]
        }
    )
    terms = {"chainId": 148, "settlementCurrency": "USDC", "settlementAmount": "3.0000001"}
    quote = respx_mock.post(f"{GAIAN}/quote").respond(
        json={
            "data": {
                **terms,
                "quoteId": "test-quote",
                "expiresAt": expiry.isoformat(),
                "fiatAmount": 79000,
                "fiatCurrency": "VND",
                "qrInfo": {"bankBin": "970407", "accountNumber": "00123456"},
            }
        }
    )
    respx_mock.post(f"{GAIAN}/orders").respond(
        json={
            "data": {
                **terms,
                "orderId": ORDER_ID,
                "statusLabel": "awaiting_deposit",
                "depositAddress": recipient,
                "memo": "synthetic order",
                "encodedTransaction": order_xdr.to_xdr(),
                "expiresAt": expiry.isoformat(),
            }
        }
    )
    respx_mock.get(f"{HORIZON}/transactions/{payment_hash}").mock(
        side_effect=[
            httpx.Response(404),
            httpx.Response(200, json={"successful": True}),
        ]
    )
    submit = respx_mock.post(f"{HORIZON}/transactions").respond(json={"hash": payment_hash})
    respx_mock.get(f"{GAIAN}/orders/{ORDER_ID}").mock(
        side_effect=[
            httpx.Response(
                200,
                json={"data": {**terms, "orderId": ORDER_ID, "statusLabel": "awaiting_deposit"}},
            ),
            httpx.Response(
                200,
                json={
                    "data": {
                        **terms,
                        "orderId": ORDER_ID,
                        "statusLabel": "completed",
                        "transactionHash": payment_hash,
                    }
                },
            ),
        ]
    )
    respx_mock.post(f"{GAIAN}/orders/{ORDER_ID}/verify").respond(
        json={
            "data": {
                "orderId": ORDER_ID,
                "status": 1,
                "statusLabel": "verified",
                "transactionHash": payment_hash,
            }
        }
    )

    result = pay(None)

    assert result.exit_code == 0, result.output
    assert lookup.called and withdrawal.called and submit.called
    (saved,) = SQLitePayoutRepository(db).list()
    assert withdrawal.calls.last.request.headers["X-Idempotency-Key"] == fystack_withdrawal_key(
        saved.idempotency_key
    )
    assert json.loads(quote.calls.last.request.content)["userId"] == env["GAIAN_USER_ID"]
    assert db.is_file()
    assert "Stellar=confirmed Gaian=completed" in result.output
    assert f"withdrawalTxHash={FUNDING_HASH}" in result.output
    assert f"paymentTxHash={payment_hash}" in result.output
    assert f"orderId={ORDER_ID}" in result.output
    for field in (
        "GAIAN_API_KEY",
        "GAIAN_SECRET",
        "FYSTACK_API_KEY",
        "FYSTACK_API_SECRET",
        "VAULT_SECRET",
    ):
        assert env[field] not in result.output


@pytest.mark.parametrize("dry_run", [False, True])
def test_verification_stops_before_payment_settings_and_calls(
    configured_environment, monkeypatch, respx_mock, dry_run
):
    _, db = configured_environment
    for field in ("FYSTACK_API_KEY", "FYSTACK_API_SECRET", "VAULT_SECRET", "GAIAN_USER_ID"):
        monkeypatch.delenv(field)
    lookup = bank_lookup(respx_mock, SUPPLIER if dry_run else "Unrelated Beneficiary")

    result = pay(None, QR, *(["--dry-run"] if dry_run else []))

    assert result.exit_code == (0 if dry_run else 1), result.output
    assert lookup.call_count == len(respx_mock.calls) == 1
    assert not db.exists()


def test_missing_gaian_key_prints_configuration_error(monkeypatch, respx_mock):
    monkeypatch.delenv("GAIAN_API_KEY", raising=False)
    monkeypatch.delenv("GAIAN_SECRET", raising=False)

    result = pay(None)

    assert result.exit_code == 1
    assert "GAIAN_API_KEY, GAIAN_SECRET" in result.output
    assert "Traceback" not in result.output
    assert not respx_mock.calls


def test_missing_payment_settings_after_match(configured_environment, monkeypatch, respx_mock):
    _, db = configured_environment
    monkeypatch.delenv("FYSTACK_WALLET_ID")
    lookup = bank_lookup(respx_mock, SUPPLIER)

    result = pay(None)

    assert result.exit_code == 1
    assert "Missing CLI settings: FYSTACK_WALLET_ID" in result.output
    assert "Traceback" not in result.output
    assert lookup.call_count == len(respx_mock.calls) == 1
    assert not db.exists()
