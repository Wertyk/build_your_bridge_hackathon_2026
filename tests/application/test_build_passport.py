from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal

import pytest

from countersign.application.build_passport import BuildPaymentPassport
from countersign.domain.passport import OracleRate, PassportApproval
from countersign.domain.payout import (
    GaianStatus,
    Order,
    Payout,
    PayoutRail,
    PayoutState,
    SignedTransaction,
    StellarStatus,
)
from countersign.domain.vop import BankDetails, Supplier, VopOutcome, verify_payee

AT = datetime(2026, 12, 10, 18, 45, tzinfo=UTC)
TREASURY_TX = "a" * 64
GAIAN_TX = "b" * 64
INVOICE_HASH = "c" * 64


class FixedOracle:
    def __init__(self):
        self.calls = []

    def usd_per_unit(self, currency):
        self.calls.append(currency)
        if currency == "PHP":
            return OracleRate(Decimal("0.016"), AT)
        return None


@pytest.fixture
def completed():
    return Payout(
        id="payout-1",
        idempotency_key="payment-1",
        qr="sample QR",
        fiat_amount=Decimal(6280),
        fiat_currency="PHP",
        approved_ceiling=Decimal(110),
        # Since TASK-16.1 a payout carries the bank details VoP verified.
        recipient=BankDetails("970407", "9704000000000018"),
        state=PayoutState.COMPLETED,
        outcome=PayoutState.COMPLETED,
        rail=PayoutRail("vault", "treasury", "Test SDF Network ; September 2015", "issuer"),
        stellar_status=StellarStatus.CONFIRMED,
        gaian_status=GaianStatus.COMPLETED,
        withdrawal_tx_hash=TREASURY_TX,
        order=Order("order-1", "deposit", "memo-1", "unsigned", AT, Decimal(100)),
        payment=SignedTransaction("signed", GAIAN_TX),
        paid_at=AT,
    )


@pytest.fixture
def evidence():
    bank = BankDetails("970407", "000123456")
    vop = verify_payee(
        invoice_name="Supplier One",
        bank_name="SUPPLIER ONE",
        bank_details=bank,
        suppliers=[Supplier("Supplier One", (bank,))],
        invoice_hash=INVOICE_HASH,
        seen_invoice_hashes=frozenset(),
    )
    return {
        "invoice_hash": INVOICE_HASH,
        "invoice_number": "INV-001",
        "supplier_name": "Supplier One",
        "batch_ceiling": Decimal(120),
        "vop": vop,
        "approvals": [("Treasury approver", AT), ("Finance approver", AT)],
        "stellar_source": "Horizon testnet",
        "gaian_source": "Gaian sandbox order status",
    }


def test_build_payment_passport_uses_both_transactions_and_order_terms(completed, evidence):
    fx = FixedOracle()
    passport = BuildPaymentPassport(fx)(completed, **evidence)

    assert passport.payout_id == completed.id
    assert passport.invoice_hash == INVOICE_HASH
    assert passport.invoice_number == "INV-001"
    assert passport.supplier_name == "Supplier One"
    assert passport.paid_at == AT
    assert passport.vop is evidence["vop"]
    assert passport.vop.outcome == VopOutcome.MATCH
    assert passport.approvals == tuple(
        PassportApproval(name, at, "countersign", "batch", Decimal(120))
        for name, at in evidence["approvals"]
    )
    assert passport.treasury_to_vault_tx == TREASURY_TX
    assert passport.vault_to_gaian_tx == GAIAN_TX
    assert (
        passport.treasury_to_vault_url
        == f"https://stellar.expert/explorer/testnet/tx/{TREASURY_TX}"
    )
    assert passport.vault_to_gaian_url == f"https://stellar.expert/explorer/testnet/tx/{GAIAN_TX}"
    assert passport.order_id == "order-1"
    assert passport.memo == "memo-1"
    assert passport.fiat_amount == Decimal(6280)
    assert passport.fiat_currency == "PHP"
    assert passport.usdc_amount == Decimal(100)
    assert passport.gaian_rate is passport.fx.gaian_rate is None
    assert passport.effective_rate == Decimal("62.8")
    assert passport.fx.spread_bps == Decimal("48.00")
    assert passport.stellar_source == evidence["stellar_source"]
    assert passport.gaian_source == evidence["gaian_source"]
    assert fx.calls == ["PHP"]


def test_legacy_reapproval_votes_keep_only_the_recoverable_ceiling(completed, evidence):
    payout = replace(
        completed,
        paid_at=None,
        reapproval_round=2,
        reapprovals=(("First operator", AT, 1, "first"), ("Second operator", AT, 2, "second")),
    )
    passport = BuildPaymentPassport(FixedOracle())(payout, **evidence)
    assert passport.paid_at is None
    assert [vote.ceiling_usdc for vote in passport.approvals if vote.kind == "reapproval"] == [
        None,
        completed.approved_ceiling,
    ]


@pytest.mark.parametrize("currency", ["VND", "THB", "IDR"])
def test_build_payment_passport_keeps_completed_outcome_and_recorded_rate(
    completed, evidence, currency
):
    mainnet = "Public Global Stellar Network ; September 2015"
    payout = replace(
        completed,
        state=PayoutState.REMAINDER_RETURNED,
        fiat_currency=currency,
        rail=replace(completed.rail, network_passphrase=mainnet),
    )
    fx = FixedOracle()
    passport = BuildPaymentPassport(fx)(payout, gaian_rate=Decimal("62.75"), **evidence)

    assert passport.gaian_rate == passport.fx.gaian_rate == Decimal("62.75")
    assert passport.effective_rate == Decimal("62.8")
    assert passport.fx.source == "none"
    assert passport.fx.oracle_rate is passport.fx.spread_bps is passport.fx.at is None
    assert passport.vault_to_gaian_url == f"https://stellar.expert/explorer/public/tx/{GAIAN_TX}"
    assert fx.calls == [currency]


@pytest.mark.parametrize(("fiat", "expected"), [(24689, "1.2344"), (24691, "1.2346")])
def test_effective_rate_rounds_midpoints_to_even(completed, evidence, fiat, expected):
    payout = replace(
        completed,
        fiat_amount=Decimal(fiat),
        order=replace(completed.order, settlement_amount=Decimal(20000)),
    )
    passport = BuildPaymentPassport(FixedOracle())(payout, **evidence)
    assert str(passport.effective_rate) == expected


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"state": PayoutState.GAIAN_VERIFIED, "outcome": None}, "completed payout"),
        (
            {"state": PayoutState.REMAINDER_RETURNED, "outcome": PayoutState.FAILED},
            "completed payout",
        ),
        ({"withdrawal_tx_hash": None}, "transaction hashes"),
        ({"payment": None}, "transaction hashes"),
        ({"payment": SignedTransaction("signed", "")}, "transaction hashes"),
        ({"order": None}, "Gaian order"),
    ],
)
def test_build_payment_passport_rejects_incomplete_evidence(completed, evidence, changes, message):
    fx = FixedOracle()

    with pytest.raises(ValueError, match=message):
        BuildPaymentPassport(fx)(replace(completed, **changes), **evidence)
    assert fx.calls == []
