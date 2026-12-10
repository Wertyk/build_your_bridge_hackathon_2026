"""Regenerate the demo API fixtures from the Gaian sandbox and TASK-15 recordings."""

import argparse
import json
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from hashlib import sha256
from pathlib import Path

from pydantic import TypeAdapter
from stellar_sdk import Network, TransactionEnvelope

from countersign.adapters.http.dto import (
    Batch,
    BatchStatus,
    Fx,
    InjectedText,
    Invoice,
    Passport,
    PayoutEvent,
)
from countersign.adapters.http.mapping import map_invoice, map_passport, map_payout_event, map_quote
from countersign.adapters.registry.json_registry import JsonSupplierRegistry
from countersign.adapters.replay.gaian import RecordedPayeeLookup
from countersign.adapters.stellar.envelope import parse_xdr
from countersign.application.verify_payee import VerifyPayee
from countersign.domain import payout, xdr_guard
from countersign.domain.vop import VopOutcome, VopResult

PROJECT = Path(__file__).resolve().parents[1]
FIXTURES = PROJECT / "tests/fixtures"
EXPECTED_OUTCOMES = {
    "match": VopOutcome.MATCH,
    "new_payee": VopOutcome.NEW_PAYEE,
    "details_changed": VopOutcome.DETAILS_CHANGED,
}
INTERMEDIATE_VERIFICATION = ("gaian_verified", "confirmed", "awaiting_deposit")
RECORDED_STEPS = (
    ("withdrawal_requested", "none", "none"),
    ("vault_funded", "none", "none"),
    ("quoted", "none", "none"),
    ("ordered", "none", "awaiting_deposit"),
    ("xdr_verified", "none", "awaiting_deposit"),
    ("signed", "none", "awaiting_deposit"),
    ("submitted", "submitted", "awaiting_deposit"),
    ("submitted", "confirmed", "awaiting_deposit"),
    INTERMEDIATE_VERIFICATION,
    ("gaian_verified", "confirmed", "processing"),
    ("completed", "confirmed", "completed"),
    ("remainder_returned", "confirmed", "completed"),
)


def build_invoices() -> tuple[list[Invoice], dict[str, VopResult]]:
    demo = json.loads((PROJECT / "demo/invoices.json").read_bytes())
    lookup = RecordedPayeeLookup(FIXTURES / "gaian/live/demo-parseqr.json")
    verify_payee = VerifyPayee(lookup, JsonSupplierRegistry(PROJECT / "demo/registry.json"))

    invoices = []
    vop_by_id = {}
    for invoice in demo["invoices"]:
        invoice_id = invoice["id"]
        recording = invoice["recording"]
        qr = lookup.qr_for(recording)
        parsed, vop = verify_payee(qr, invoice["supplierName"])
        expected = EXPECTED_OUTCOMES[recording]
        if vop.outcome != expected:
            raise ValueError(
                f"{invoice_id}: expected VoP outcome {expected.name}, got {vop.outcome.name}"
            )
        if parsed.amount is None or parsed.currency_alpha is None:
            raise ValueError(f"{invoice_id}: the recorded QR must provide an amount and currency")
        if parsed.purpose != invoice["invoiceNumber"]:
            raise ValueError(
                f"{invoice_id}: the invoice number differs from the recorded QR purpose"
            )

        invoices.append(
            map_invoice(
                invoice_id=invoice_id,
                invoice_hash=sha256(qr.encode("utf-8")).hexdigest(),
                invoice_number=invoice["invoiceNumber"],
                supplier_name=invoice["supplierName"],
                currency=parsed.currency_alpha,
                amount=parsed.amount,
                received_at=datetime.fromisoformat(invoice["receivedAt"]),
                vop=vop,
                injected_text=[
                    InjectedText.model_validate(text) for text in invoice["injectedText"]
                ],
            )
        )
        vop_by_id[invoice_id] = vop
    return invoices, vop_by_id


def _read_record(path: str) -> dict:
    return json.loads((FIXTURES / path).read_bytes(), parse_float=Decimal)


def _require_equal(field: str, expected: object, *recorded: object) -> None:
    if any(value != expected for value in recorded):
        raise ValueError(f"TASK-15 recordings disagree on {field}")


def _check_transfer(
    label: str,
    transaction: dict,
    *,
    source: str,
    destination: str,
    issuer: str,
    amount: Decimal,
) -> None:
    _require_equal(f"{label} success", True, transaction["successful"])
    (operation,) = transaction["operations"]
    _require_equal(f"{label} operation type", "payment", operation["type"])
    _require_equal(f"{label} source", source, transaction["source_account"], operation["from"])
    _require_equal(f"{label} destination", destination, operation["to"])
    _require_equal(
        f"{label} asset", ("USDC", issuer), (operation["asset_code"], operation["asset_issuer"])
    )
    _require_equal(f"{label} amount", amount, Decimal(operation["amount"]))


def _recorded_approvals(
    withdrawal: dict, record: dict, required: int
) -> list[tuple[str, datetime]]:
    rail = record["rail"]
    transaction = withdrawal["transaction"]
    _require_equal("withdrawal ID", record["withdrawal_ref"]["id"], withdrawal["id"])
    _require_equal("withdrawal status", "SUCCESS", withdrawal["status"])
    _require_equal("Fystack transaction status", "confirmed", transaction["status"])
    _require_equal(
        "withdrawal transaction hash", record["withdrawal_tx_hash"], transaction["tx_hash"]
    )
    _require_equal(
        "withdrawal amount",
        Decimal(record["approved_ceiling"]),
        Decimal(withdrawal["amount"]),
        Decimal(transaction["amount"]),
    )
    _require_equal("withdrawal source", rail["treasury_address"], transaction["from_address"])
    _require_equal(
        "withdrawal destination",
        rail["vault_address"],
        withdrawal["recipient_address"],
        transaction["to_address"],
    )
    approved = [row for row in withdrawal["withdrawal_approvals"] if row["status"] == "APPROVED"]
    if len(approved) < max(required, withdrawal["approval_threshold"]):
        raise ValueError("TASK-15 records too few approved Fystack withdrawals for the demo")
    for row in approved:
        _require_equal("approved withdrawal ID", withdrawal["id"], row["withdrawal_id"])
    return [
        ("Treasury approver (Fystack)", datetime.fromisoformat(row["updated_at"]))
        for row in approved
    ]


def _build_events(
    record: dict, gaian: dict, horizon: dict, guard: xdr_guard.GuardResult
) -> list[PayoutEvent]:
    transcript = (FIXTURES / "api/live/e2e-cli-transcript.txt").read_text(encoding="utf-8")
    rows = [
        dict(field.split("=", 1) for field in line.split())
        for line in transcript.splitlines()
        if line.startswith("step=")
    ]
    _require_equal(
        "CLI payout sequence",
        RECORDED_STEPS,
        tuple((row["step"], row["Stellar"], row["Gaian"]) for row in rows),
    )

    references = {
        "withdrawalTxHash": record["withdrawal_tx_hash"],
        "paymentTxHash": record["payment"]["tx_hash"],
        "remainderTxHash": record["remainder"]["tx_hash"],
        "orderId": record["order"]["id"],
    }
    results = [
        dict(field.split("=", 1) for field in line.split()[1:])
        for line in transcript.splitlines()
        if line.startswith("result step=")
    ]
    for key, value in references.items():
        _require_equal(
            f"CLI {key}",
            value,
            results[-1].get(key),
            *(result[key] for result in results[:-1] if key in result),
        )
    for key, value in (
        ("step", record["state"]),
        ("Stellar", record["stellar_status"]),
        ("Gaian", record["gaian_status"]),
        ("outcome", record["outcome"]),
    ):
        _require_equal(f"CLI final {key}", value, results[-1].get(key))

    payment_at = horizon["vault_to_gaian"]["created_at"]
    times = {
        "withdrawal_requested": record["withdrawal_started_at"],
        "vault_funded": horizon["treasury_to_vault"]["created_at"],
        "quoted": gaian["createdAt"],
        "ordered": gaian["createdAt"],
        "xdr_verified": payment_at,
        "signed": payment_at,
        "submitted": payment_at,
        "gaian_verified": gaian["updatedAt"],
        "completed": gaian["updatedAt"],
        "remainder_returned": horizon["remainder"]["created_at"],
    }
    events = []
    for row in rows:
        step = payout.PayoutState(row["step"])
        stellar = payout.StellarStatus(row["Stellar"])
        gaian_status = payout.GaianStatus(row["Gaian"])
        order_id = references["orderId"] if gaian_status != payout.GaianStatus.NONE else None
        payment_hash = (
            references["paymentTxHash"]
            if step == payout.PayoutState.SIGNED or stellar != payout.StellarStatus.NONE
            else None
        )
        _require_equal(f"CLI {step} order ID", order_id, row.get("orderId"))
        _require_equal(
            f"CLI {step} payment transaction hash", payment_hash, row.get("paymentTxHash")
        )
        if (step, stellar, gaian_status) == INTERMEDIATE_VERIFICATION:
            continue
        events.append(
            map_payout_event(
                record["id"],
                payout.PayoutEvent(
                    step=step,
                    at=datetime.fromisoformat(times[step]),
                    stellar_status=stellar,
                    gaian_status=gaian_status,
                    tx_hash=row.get("paymentTxHash"),
                    order_id=row.get("orderId"),
                    failure_reason=None,
                ),
                guard_result=guard if step == payout.PayoutState.XDR_VERIFIED else None,
            )
        )
    return events


def _check_stellar(
    record: dict, horizon: dict, rail: payout.PayoutRail, order: payout.Order, ceiling: Decimal
) -> xdr_guard.GuardResult:
    _require_equal("Stellar network", Network.TESTNET_NETWORK_PASSPHRASE, rail.network_passphrase)
    treasury_tx = horizon["treasury_to_vault"]
    payment_tx = horizon["vault_to_gaian"]
    remainder_tx = horizon["remainder"]
    _require_equal("withdrawal transaction hash", record["withdrawal_tx_hash"], treasury_tx["hash"])
    _require_equal("payment transaction hash", record["payment"]["tx_hash"], payment_tx["hash"])
    _require_equal(
        "remainder transaction hash", record["remainder"]["tx_hash"], remainder_tx["hash"]
    )
    _require_equal(
        "payment memo", ("text", order.memo), (payment_tx["memo_type"], payment_tx["memo"])
    )
    _check_transfer(
        "withdrawal",
        treasury_tx,
        source=rail.treasury_address,
        destination=rail.vault_address,
        issuer=rail.usdc_issuer,
        amount=ceiling,
    )
    _check_transfer(
        "payment",
        payment_tx,
        source=rail.vault_address,
        destination=order.deposit_address,
        issuer=rail.usdc_issuer,
        amount=order.settlement_amount,
    )
    _check_transfer(
        "remainder",
        remainder_tx,
        source=rail.vault_address,
        destination=rail.treasury_address,
        issuer=rail.usdc_issuer,
        amount=ceiling - order.settlement_amount,
    )

    guard = xdr_guard.check_payment(
        order.expected_payment(rail), parse_xdr(record["payment"]["xdr"], rail.network_passphrase)
    )
    if not guard.ok:
        failed = ", ".join(check.name for check in guard.checks if not check.ok)
        raise ValueError(f"Recorded payment XDR failed the guard: {failed}")
    _require_equal(
        "payment XDR transaction hash",
        payment_tx["hash"],
        TransactionEnvelope.from_xdr(record["payment"]["xdr"], rail.network_passphrase).hash_hex(),
        TransactionEnvelope.from_xdr(order.encoded_xdr, rail.network_passphrase).hash_hex(),
    )
    _require_equal(
        "remainder XDR transaction hash",
        remainder_tx["hash"],
        TransactionEnvelope.from_xdr(
            record["remainder"]["xdr"], rail.network_passphrase
        ).hash_hex(),
    )
    return guard


def build_payout_fixtures(
    invoice: Invoice, vop: VopResult
) -> tuple[Batch, list[PayoutEvent], Passport]:
    record = _read_record("api/live/e2e-payout-record.json")
    gaian = _read_record("gaian/live/e2e-order-status.json")
    horizon = _read_record("stellar/live/e2e-transactions.json")
    withdrawal = _read_record("fystack/live/e2e-withdrawal-status.json")
    rail = payout.PayoutRail(**record["rail"])
    ceiling = payout.amount(Decimal(record["approved_ceiling"]))
    fiat_amount = Decimal(record["fiat_amount"])
    fiat_currency = record["fiat_currency"]
    order_data = record["order"]
    order = payout.Order(
        id=order_data["id"],
        deposit_address=order_data["deposit_address"],
        memo=order_data["memo"],
        encoded_xdr=order_data["encoded_xdr"],
        settlement_amount=Decimal(order_data["settlement_amount"]),
        expires_at=datetime.fromisoformat(order_data["expires_at"]),
        status=payout.GaianStatus(order_data["status"]),
    )
    quote_data = record["quote"]
    quote = payout.Quote(
        id=quote_data["id"],
        usdc_amount=Decimal(quote_data["usdc_amount"]),
        fiat_amount=Decimal(quote_data["fiat_amount"]),
        fiat_currency=quote_data["fiat_currency"],
        expires_at=datetime.fromisoformat(quote_data["expires_at"]),
    )
    invoice_hash = sha256(record["qr"].encode("utf-8")).hexdigest()
    _require_equal("invoice QR hash", invoice.invoice_hash, invoice_hash)
    _require_equal(
        "fiat amount",
        fiat_amount,
        Decimal(invoice.amount),
        quote.fiat_amount,
        Decimal(gaian["fiatAmount"]),
    )
    _require_equal(
        "fiat currency", fiat_currency, invoice.currency, quote.fiat_currency, gaian["fiatCurrency"]
    )
    _require_equal("settlement amount", order.settlement_amount, quote.usdc_amount)
    # Gaian's status response rounds the settlement amount to six decimals.
    _require_equal(
        "Gaian status settlement amount",
        order.settlement_amount.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP),
        Decimal(gaian["settlementAmount"]),
    )
    _require_equal("Gaian order ID", order.id, gaian["orderId"])
    _require_equal("Gaian deposit address", order.deposit_address, gaian["depositAddress"])
    _require_equal(
        "Gaian settlement rail", (148, "USDC"), (gaian["chainId"], gaian["settlementCurrency"])
    )
    payment_hash = record["payment"]["tx_hash"]
    treasury_hash = record["withdrawal_tx_hash"]
    _require_equal("payment transaction hash", payment_hash, gaian["transactionHash"])
    _require_equal("payout state", "remainder_returned", record["state"])
    _require_equal("payout outcome", "completed", record["outcome"])
    _require_equal("Stellar status", "confirmed", record["stellar_status"])
    _require_equal("Gaian status", "completed", record["gaian_status"], gaian["statusLabel"])
    _require_equal("payout failure reason", None, record["failure_reason"])

    approvals = _recorded_approvals(withdrawal, record, vop.required_approvals)
    guard = _check_stellar(record, horizon, rail, order, ceiling)
    events = _build_events(record, gaian, horizon, guard)
    passport = map_passport(
        payout_id=record["id"],
        invoice_hash=invoice_hash,
        vop=vop,
        approvals=approvals,
        treasury_to_vault_tx=treasury_hash,
        vault_to_gaian_tx=payment_hash,
        order_id=order.id,
        fiat_amount=fiat_amount,
        fiat_currency=fiat_currency,
        usdc_amount=order.settlement_amount,
        fx=Fx(source="none", rate=None, gaian_rate=gaian["exchangeRate"], spread_bps=None, at=None),
        stellar_source="Horizon testnet",
        gaian_source="Gaian sandbox order status",
        reference_line=(
            f"order {order.id} · vault-tx {payment_hash} · treasury-tx {treasury_hash}"
            f" · {fiat_amount.normalize():f} {fiat_currency} · {order.settlement_amount:f} USDC"
            f" · {record['outcome']}"
        ),
    )
    batch = Batch(
        id="batch-match",
        invoice_ids=[invoice.id],
        ceiling_usdc=format(ceiling, "f"),
        approvals=passport.approvals,
        required_approvals=vop.required_approvals,
        status=BatchStatus.PAID,
        quote=map_quote(quote),
        payout_id=record["id"],
    )
    return batch, events, passport


def _write_json(destination: Path, value: object) -> None:
    content = json.dumps(value, ensure_ascii=False, indent=2) + "\n"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(content.encode("utf-8"))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--output", type=Path, help="write only invoices.json to this file")
    output.add_argument("--output-dir", type=Path, default=FIXTURES / "api")
    args = parser.parse_args()

    invoices, vop_by_id = build_invoices()
    invoice_json = TypeAdapter(list[Invoice]).dump_python(invoices, mode="json", by_alias=True)
    if args.output is not None:
        _write_json(args.output, invoice_json)
        return

    match_invoice = next(invoice for invoice in invoices if invoice.id == "match")
    batch, events, passport = build_payout_fixtures(match_invoice, vop_by_id[match_invoice.id])
    awaiting_approval = batch.model_copy(
        update={"approvals": [], "status": BatchStatus.AWAITING_APPROVAL, "payout_id": None}
    )
    _write_json(args.output_dir / "invoices.json", invoice_json)
    _write_json(args.output_dir / "batch.json", batch.model_dump(mode="json", by_alias=True))
    _write_json(
        args.output_dir / "batch-awaiting-approval.json",
        awaiting_approval.model_dump(mode="json", by_alias=True),
    )
    _write_json(
        args.output_dir / "payout-events.json",
        TypeAdapter(list[PayoutEvent]).dump_python(events, mode="json", by_alias=True),
    )
    _write_json(args.output_dir / "passport.json", passport.model_dump(mode="json", by_alias=True))


if __name__ == "__main__":
    main()
