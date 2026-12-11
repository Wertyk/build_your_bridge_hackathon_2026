from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from pydantic import ValidationError

from countersign.adapters.http.dto import (
    Approval,
    Batch,
    BatchRow,
    Fx,
    InjectedText,
    PayoutEvent,
    QrDetails,
    Quote,
)
from countersign.adapters.http.mapping import (
    map_guard_result,
    map_invoice,
    map_passport,
    map_payout,
    map_payout_event,
    map_quote,
    map_vop,
)
from countersign.domain import payout, vop, xdr_guard
from countersign.domain.passport import PassportApproval

NOW = datetime(2026, 12, 10, 12, tzinfo=UTC)


def _verify(**overrides: object) -> vop.VopResult:
    details = vop.BankDetails("123456", "test-account-9876")
    fields = {
        "invoice_name": "Example A",
        "bank_name": "Example B",
        "bank_details": details,
        "suppliers": [vop.Supplier("Example A", (details,))],
        "invoice_hash": "invoice-hash",
        "seen_invoice_hashes": set(),
    }
    return vop.verify_payee(**{**fields, **overrides})


@pytest.mark.parametrize(
    ("overrides", "outcome", "approvals", "blocked"),
    [
        ({"bank_name": "Example A"}, "MATCH", 1, False),
        ({}, "CLOSE", 2, False),
        ({"bank_name": None}, "NO_MATCH", 0, True),
        ({"suppliers": []}, "NEW_PAYEE", 2, False),
        ({"bank_details": vop.BankDetails("123456", "different")}, "DETAILS_CHANGED", 0, True),
        ({"seen_invoice_hashes": {"invoice-hash"}}, "DUPLICATE_INVOICE", 0, True),
    ],
)
def test_vop_maps_every_outcome(overrides, outcome, approvals, blocked):
    domain_result = _verify(**overrides)
    wire = map_vop(domain_result).model_dump(mode="json", by_alias=True)
    registered_accounts = (
        []
        if outcome in {"NEW_PAYEE", "DUPLICATE_INVOICE"}
        else [{"bankBin": "123456", "account": "•••• 9876"}]
    )

    assert wire == {
        "outcome": outcome,
        "requiredApprovals": approvals,
        "blocked": blocked,
        "similarity": domain_result.similarity,
        "invoiceName": domain_result.invoice_name,
        "bankName": domain_result.bank_name,
        "bankNameSupplier": domain_result.bank_name_supplier,
        "bankNameSupplierAccountOnFile": domain_result.bank_name_supplier_account_on_file,
        "registeredAccounts": registered_accounts,
        "nameDiff": {
            side: [{"kind": segment.kind, "text": segment.text} for segment in segments]
            for side, segments in (
                ("invoice", domain_result.name_diff.invoice),
                ("bank", domain_result.name_diff.bank),
            )
        },
    }


def test_invoice_uses_aliases_and_masks_qr_account():
    invoice = map_invoice(
        invoice_id="invoice-id",
        invoice_hash="invoice-hash",
        invoice_number="INV-001",
        supplier_name="Example A",
        currency="VND",
        amount=Decimal(1250),
        received_at=NOW,
        vop=_verify(),
        injected_text=[InjectedText(page=1, text="Unit test excerpt")],
    )
    wire = invoice.model_dump(mode="json", by_alias=True)

    assert wire == {
        "id": "invoice-id",
        "invoiceHash": "invoice-hash",
        "invoiceNumber": "INV-001",
        "supplierName": "Example A",
        "status": "open",
        "batchId": None,
        "payoutId": None,
        "currency": "VND",
        "amount": "1250.0000000",
        "qr": {"bankBin": "123456", "account": "•••• 9876"},
        "receivedAt": "2026-12-10T12:00:00Z",
        "vop": map_vop(_verify()).model_dump(mode="json", by_alias=True),
        "injectedText": [{"page": 1, "text": "Unit test excerpt", "ignored": True}],
        "duplicateWarning": None,
    }
    with pytest.raises(ValidationError):
        QrDetails(bank_bin="123456", account="9876")
    with pytest.raises(ValidationError):
        InjectedText(page=1, text="Unit test excerpt", ignored=False)


def test_qr_details_preserve_leading_zero_in_bank_bin():
    details = QrDetails(bank_bin="012345", account="•••• 9876")
    assert details.model_dump(by_alias=True)["bankBin"] == "012345"


@pytest.mark.parametrize("bank_bin", ["•••• 3456", "12345", "0123456", "1234ab", 123456])
def test_qr_details_reject_invalid_bank_bin(bank_bin):
    with pytest.raises(ValidationError, match="bank_bin"):
        QrDetails(bank_bin=bank_bin, account="•••• 9876")


def test_quote_maps_exact_decimal_amounts():
    quote = payout.Quote("quote-id", Decimal("1.2345678"), Decimal(25000), "VND", NOW)

    assert map_quote(quote).model_dump(mode="json", by_alias=True) == {
        "id": "quote-id",
        "usdcAmount": "1.2345678",
        "fiatAmount": "25000.0000000",
        "fiatCurrency": "VND",
        "expiresAt": "2026-12-10T12:00:00Z",
    }


def test_batch_serializes_approval_records_and_nullable_fields():
    batch = Batch(
        id="batch-id",
        invoice_ids=["invoice-id"],
        ceiling_usdc="1.5000000",
        approvals=[
            Approval(
                approver="Operator",
                at=NOW,
                source="countersign",
                kind="batch",
                ceiling_usdc="1.5000000",
            )
        ],
        required_approvals=2,
        status="awaiting_approval",
        rows=[BatchRow(invoice_id="invoice-id", payout_id=None, state=None, outcome=None)],
    )

    assert batch.model_dump(mode="json") == {
        "id": "batch-id",
        "invoiceIds": ["invoice-id"],
        "ceilingUsdc": "1.5000000",
        "approvals": [
            {
                "approver": "Operator",
                "at": "2026-12-10T12:00:00Z",
                "source": "countersign",
                "kind": "batch",
                "ceilingUsdc": "1.5000000",
            }
        ],
        "requiredApprovals": 2,
        "status": "awaiting_approval",
        "quote": None,
        "payoutId": None,
        "rows": [{"invoiceId": "invoice-id", "payoutId": None, "state": None, "outcome": None}],
    }


def test_batch_rejects_unknown_status():
    with pytest.raises(ValidationError, match="status"):
        Batch(
            id="batch-id",
            invoice_ids=["invoice-id"],
            ceiling_usdc="1.5000000",
            approvals=[],
            required_approvals=2,
            status="pending_approval",
            rows=[BatchRow(invoice_id="invoice-id", payout_id=None, state=None, outcome=None)],
        )


@pytest.mark.parametrize("amount", [1.25, Decimal("1.2500000"), "1.25", "1.25e0", "-1.2500000"])
def test_quote_rejects_noncanonical_money(amount):
    with pytest.raises(ValidationError, match="usdcAmount"):
        Quote.model_validate(
            {
                "id": "quote-id",
                "usdcAmount": amount,
                "fiatAmount": "25000.0000000",
                "fiatCurrency": "VND",
                "expiresAt": NOW,
            }
        )


def test_payout_start_returns_only_public_id():
    transfer = payout.Payout(
        "payout-id",
        "retry-key",
        "raw-qr",
        Decimal(1250),
        "VND",
        Decimal(1),
        recipient=vop.BankDetails("970407", "00123456"),
    )

    assert map_payout(transfer).model_dump(mode="json", by_alias=True) == {"id": "payout-id"}


def test_event_preserves_stellar_confirmation_when_gaian_fails():
    event = payout.PayoutEvent(
        payout.PayoutState.FAILED,
        payout.StellarStatus.CONFIRMED,
        payout.GaianStatus.FAILED,
        "payment-hash",
        "order-id",
        NOW,
        "Gaian payout failed",
    )
    dto = map_payout_event("payout-id", event)
    wire = dto.model_dump(mode="json", by_alias=True)

    assert wire == {
        "payoutId": "payout-id",
        "step": "failed",
        "at": "2026-12-10T12:00:00Z",
        "stellarStatus": "confirmed",
        "gaianStatus": "failed",
        "txHash": "payment-hash",
        "orderId": "order-id",
        "message": "Gaian payout failed",
        "xdrChecks": None,
    }
    assert PayoutEvent.model_validate(wire) == dto


def test_event_can_report_ledger_failure_if_observed():
    event = payout.PayoutEvent(
        payout.PayoutState.FAILED,
        payout.StellarStatus.SUBMITTED,
        payout.GaianStatus.AWAITING_DEPOSIT,
        "payment-hash",
        "order-id",
        NOW,
        None,
    )
    dto = map_payout_event("payout-id", event, ledger_status=payout.LedgerStatus.FAILED)
    wire = dto.model_dump(mode="json", by_alias=True)

    assert wire["stellarStatus"] == "failed"
    assert wire["gaianStatus"] == "awaiting_deposit"


def test_guard_checks_preserve_numbers_pairs_and_invalid_values():
    expiration = int((NOW + timedelta(minutes=2)).timestamp())
    bounds = xdr_guard.TimeBounds(int(NOW.timestamp()), expiration)
    expected = xdr_guard.ExpectedPayment(
        "test network", "vault", "deposit", "issuer", Decimal("1.23"), "reference", expiration
    )
    parsed = xdr_guard.ParsedPayment(
        "test network",
        "vault",
        (
            xdr_guard.ParsedOperation(
                "payment",
                destination="deposit",
                asset_code="USDC",
                asset_issuer="issuer",
                amount=Decimal("NaN"),
            ),
        ),
        "MEMO_TEXT",
        "reference",
        bounds,
    )
    result = xdr_guard.check_payment(expected, parsed)
    dto = map_guard_result(result)
    by_name = {item.name: item.model_dump(mode="json", by_alias=True) for item in dto}

    assert list(by_name) == [check.name for check in result.checks]
    assert by_name["operation_count"]["actual"] == 1
    assert by_name["asset"]["actual"] == ["USDC", "issuer"]
    assert by_name["timebounds"]["actual"] == {"minTime": bounds.min_time, "maxTime": expiration}
    assert by_name["amount"] == {
        "name": "amount",
        "ok": False,
        "expected": "1.2300000",
        "actual": "NaN",
    }
    event = payout.PayoutEvent(
        payout.PayoutState.FAILED,
        payout.StellarStatus.NONE,
        payout.GaianStatus.AWAITING_DEPOSIT,
        None,
        "order-id",
        NOW,
        "XDR guard rejected payment: amount",
    )
    mapped = map_payout_event("payout-id", event, guard_result=result)
    assert mapped.xdr_checks == dto
    assert mapped.stellar_status == "none"


def test_passport_maps_exact_amounts_and_preserves_audit_references():
    passport = map_passport(
        payout_id="payout-id",
        invoice_hash="invoice-hash",
        invoice_number="INV-001",
        supplier_name="Example A",
        paid_at=NOW,
        vop=_verify(bank_name="Example A"),
        approvals=[PassportApproval("Operator", NOW, "countersign", "batch", Decimal("1.5"))],
        treasury_to_vault_tx="treasury-hash",
        vault_to_gaian_tx="payment-hash",
        order_id="order-id",
        fiat_amount=Decimal(25000),
        fiat_currency="VND",
        usdc_amount=Decimal("1.2345678"),
        fx=Fx(
            source="none",
            rate=None,
            gaian_rate="20250.1",
            effective_rate="20250.0015",
            spread_bps=None,
            at=None,
        ),
        stellar_source="Horizon",
        gaian_source="verify",
        reference_line="order-id treasury-hash payment-hash 25000 VND completed",
    )
    wire = passport.model_dump(mode="json", by_alias=True)

    assert wire["payoutId"] == "payout-id"
    assert wire["invoiceHash"] == "invoice-hash"
    assert wire["vop"]["outcome"] == "MATCH"
    assert wire["approvals"] == [
        {
            "approver": "Operator",
            "at": "2026-12-10T12:00:00Z",
            "source": "countersign",
            "kind": "batch",
            "ceilingUsdc": "1.5000000",
        }
    ]
    assert wire["treasuryToVaultTx"] == "treasury-hash"
    assert wire["vaultToGaianTx"] == "payment-hash"
    assert wire["orderId"] == "order-id"
    assert wire["fiatAmount"] == "25000.0000000"
    assert wire["fiatCurrency"] == "VND"
    assert wire["usdcAmount"] == "1.2345678"
    assert wire["fx"] == {
        "source": "none",
        "rate": None,
        "gaianRate": "20250.1",
        "effectiveRate": "20250.0015",
        "spreadBps": None,
        "at": None,
    }
    assert wire["statusSources"] == {"stellar": "Horizon", "gaian": "verify"}
    assert wire["referenceLine"] == "order-id treasury-hash payment-hash 25000 VND completed"
