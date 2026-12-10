import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

import httpx
import pytest
from stellar_sdk import Account, Asset, Keypair, Network, TransactionBuilder
from typer.testing import CliRunner

from countersign.adapters.sqlite.payout_repository import SQLitePayoutRepository
from countersign.bootstrap import CliServices, build_payout_runner
from countersign.domain.payout import (
    GaianStatus,
    LedgerStatus,
    Order,
    OrderStatus,
    PayoutRail,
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
from countersign.entrypoints.cli import app

NOW = datetime(2026, 12, 10, tzinfo=UTC)
EXPIRY = NOW + timedelta(minutes=2)
SUPPLIER = "Maviren Portafeli"
QR = generate_vietqr(bank_bin="970407", account_number="00123456", amount=Decimal(79000))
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
        assert (qr, supplier) == (QR, SUPPLIER)
        parsed = parse_qr(qr)
        details = BankDetails(parsed.bank_bin, parsed.account_number)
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
        assert (qr, fiat_amount, fiat_currency) == (QR, Decimal(79000), "VND")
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
    assert "step=vault_funded" in result.output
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
    assert "step=failed Stellar=failed Gaian=awaiting_deposit" in result.output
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
    assert UUID(withdrawal.calls.last.request.headers["X-Idempotency-Key"]).version == 5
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
