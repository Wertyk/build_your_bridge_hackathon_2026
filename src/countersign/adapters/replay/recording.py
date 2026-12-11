"""Validate the captured testnet payout and load it with the demo seed data."""

import json
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal, DecimalException
from itertools import pairwise
from pathlib import Path

from pydantic import TypeAdapter
from stellar_sdk import Network, TransactionEnvelope
from stellar_sdk.exceptions import SdkError

from countersign.adapters.fystack.gateway import map_withdrawal_approvals
from countersign.adapters.stellar.envelope import parse_xdr
from countersign.application.execute_payout import payout_event_tx_hash
from countersign.domain import payout, xdr_guard
from countersign.domain.batch import InvoiceRecord
from countersign.domain.vop import Supplier

from .errors import ReplayMismatch, require_equal
from .gaian import RecordedPayeeLookup
from .invoices import DemoInvoice, build_demo_invoices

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


def _check_transfer(
    label: str,
    transaction: dict,
    *,
    source: str,
    destination: str,
    issuer: str,
    amount: Decimal,
) -> None:
    require_equal(f"{label} success", True, transaction["successful"])
    (operation,) = transaction["operations"]
    require_equal(f"{label} operation type", "payment", operation["type"])
    require_equal(f"{label} source", source, transaction["source_account"], operation["from"])
    require_equal(f"{label} destination", destination, operation["to"])
    require_equal(
        f"{label} asset", ("USDC", issuer), (operation["asset_code"], operation["asset_issuer"])
    )
    require_equal(f"{label} amount", amount, Decimal(operation["amount"]))


def _recorded_approvals(
    withdrawal: dict, record: dict, required: int
) -> tuple[payout.CustodyApproval, ...]:
    rail = record["rail"]
    transaction = withdrawal["transaction"]
    require_equal("withdrawal ID", record["withdrawal_ref"]["id"], withdrawal["id"])
    require_equal("withdrawal status", "SUCCESS", withdrawal["status"])
    require_equal("Fystack transaction status", "confirmed", transaction["status"])
    require_equal(
        "withdrawal transaction hash", record["withdrawal_tx_hash"], transaction["tx_hash"]
    )
    require_equal(
        "withdrawal amount",
        Decimal(record["approved_ceiling"]),
        Decimal(withdrawal["amount"]),
        Decimal(transaction["amount"]),
    )
    require_equal("withdrawal source", rail["treasury_address"], transaction["from_address"])
    require_equal(
        "withdrawal destination",
        rail["vault_address"],
        withdrawal["recipient_address"],
        transaction["to_address"],
    )
    approvals = map_withdrawal_approvals(
        withdrawal["withdrawal_approvals"], withdrawal["id"], role="Treasury approver (Fystack)"
    )
    if len(approvals) < max(required, withdrawal["approval_threshold"]):
        raise ReplayMismatch("TASK-15 records too few approved Fystack withdrawals for the demo")
    return approvals


def _build_events(
    saved: payout.Payout, gaian: dict, horizon: dict, transcript: str
) -> list[payout.PayoutEvent]:
    assert saved.payment and saved.remainder and saved.order and saved.withdrawal_started_at
    rows = [
        dict(field.split("=", 1) for field in line.split())
        for line in transcript.splitlines()
        if line.startswith("step=")
    ]
    require_equal(
        "CLI payout sequence",
        RECORDED_STEPS,
        tuple((row["step"], row["Stellar"], row["Gaian"]) for row in rows),
    )

    references = {
        "withdrawalTxHash": saved.withdrawal_tx_hash,
        "paymentTxHash": saved.payment.tx_hash,
        "remainderTxHash": saved.remainder.tx_hash,
        "orderId": saved.order.id,
    }
    results = [
        dict(field.split("=", 1) for field in line.split()[1:])
        for line in transcript.splitlines()
        if line.startswith("result step=")
    ]
    if not results:
        raise ReplayMismatch("The CLI transcript is missing its payout results")
    for key, value in references.items():
        require_equal(
            f"CLI {key}",
            value,
            results[-1].get(key),
            *(result[key] for result in results[:-1] if key in result),
        )
    for key, value in (
        ("step", saved.state),
        ("Stellar", saved.stellar_status),
        ("Gaian", saved.gaian_status),
        ("outcome", saved.outcome),
    ):
        require_equal(f"CLI final {key}", value, results[-1].get(key))

    payment_at = horizon["vault_to_gaian"]["created_at"]
    times = {
        "withdrawal_requested": saved.withdrawal_started_at.isoformat(),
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
        # TASK-15's CLI log kept the payment hash even on the refund step.
        payment_hash = (
            references["paymentTxHash"]
            if step == payout.PayoutState.SIGNED or stellar != payout.StellarStatus.NONE
            else None
        )
        require_equal(f"CLI {step} order ID", order_id, row.get("orderId"))
        require_equal(
            f"CLI {step} payment transaction hash", payment_hash, row.get("paymentTxHash")
        )
        events.append(
            payout.PayoutEvent(
                step=step,
                at=datetime.fromisoformat(times[step]),
                stellar_status=stellar,
                gaian_status=gaian_status,
                tx_hash=payout_event_tx_hash(saved, step),
                order_id=row.get("orderId"),
                failure_reason=None,
            )
        )
    if any(current.at > following.at for current, following in pairwise(events)):
        raise ReplayMismatch("The recorded payout timestamps are out of order")
    return events


def _check_stellar(
    record: dict, horizon: dict, rail: payout.PayoutRail, order: payout.Order, ceiling: Decimal
) -> xdr_guard.GuardResult:
    require_equal("Stellar network", Network.TESTNET_NETWORK_PASSPHRASE, rail.network_passphrase)
    treasury_tx = horizon["treasury_to_vault"]
    payment_tx = horizon["vault_to_gaian"]
    remainder_tx = horizon["remainder"]
    if not 0 < treasury_tx["ledger"] < payment_tx["ledger"] < remainder_tx["ledger"]:
        raise ReplayMismatch("The recorded Horizon ledgers are out of order")
    require_equal("withdrawal transaction hash", record["withdrawal_tx_hash"], treasury_tx["hash"])
    require_equal("payment transaction hash", record["payment"]["tx_hash"], payment_tx["hash"])
    require_equal(
        "remainder transaction hash", record["remainder"]["tx_hash"], remainder_tx["hash"]
    )
    require_equal(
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
        raise ReplayMismatch(f"Recorded payment XDR failed the guard: {failed}")
    require_equal(
        "payment XDR transaction hash",
        payment_tx["hash"],
        TransactionEnvelope.from_xdr(record["payment"]["xdr"], rail.network_passphrase).hash_hex(),
        TransactionEnvelope.from_xdr(order.encoded_xdr, rail.network_passphrase).hash_hex(),
    )
    require_equal(
        "remainder XDR transaction hash",
        remainder_tx["hash"],
        TransactionEnvelope.from_xdr(
            record["remainder"]["xdr"], rail.network_passphrase
        ).hash_hex(),
    )
    for label, tx in (("payment", payment_tx), ("remainder", remainder_tx)):
        signed = record[label]
        parsed = parse_xdr(signed["xdr"], rail.network_passphrase)
        if parsed.timebounds is None:
            raise ReplayMismatch(f"The recorded {label} XDR has no timebounds")
        require_equal(
            f"{label} XDR expiry",
            parsed.timebounds.max_time,
            int(datetime.fromisoformat(signed["expires_at"]).timestamp()),
        )
        if datetime.fromisoformat(tx["created_at"]).timestamp() >= parsed.timebounds.max_time:
            raise ReplayMismatch(f"The recorded {label} closed outside its XDR timebounds")
    return guard


@dataclass(frozen=True)
class PayoutEvidence:
    final: payout.Payout
    approvals: tuple[payout.CustodyApproval, ...]
    events: list[payout.PayoutEvent]
    guard: xdr_guard.GuardResult
    gaian_rate: Decimal


def validate_payout(
    record: dict,
    gaian: dict,
    horizon: dict,
    withdrawal: dict,
    transcript: str,
    invoice: InvoiceRecord,
) -> PayoutEvidence:
    saved = TypeAdapter(payout.Payout).validate_python(
        {**record, "recipient": invoice.vop.bank_details}
    )
    rail, quote, order = saved.rail, saved.quote, saved.order
    if rail is None or quote is None or order is None or not saved.payment or not saved.remainder:
        raise ReplayMismatch("The recorded payout is missing its rail, quote, order or XDR")
    ceiling, fiat_amount, fiat_currency = (
        saved.approved_ceiling,
        saved.fiat_amount,
        saved.fiat_currency,
    )
    require_equal("invoice QR", invoice.qr, record["qr"])
    require_equal("invoice QR hash", invoice.invoice_hash, saved.id)
    require_equal(
        "fiat amount",
        fiat_amount,
        invoice.fiat_amount,
        quote.fiat_amount,
        Decimal(gaian["fiatAmount"]),
    )
    require_equal(
        "fiat currency",
        fiat_currency,
        invoice.fiat_currency,
        quote.fiat_currency,
        gaian["fiatCurrency"],
    )
    require_equal("settlement amount", order.settlement_amount, quote.usdc_amount)
    # Gaian's status response rounds the settlement amount to six decimals.
    require_equal(
        "Gaian status settlement amount",
        order.settlement_amount.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP),
        Decimal(gaian["settlementAmount"]),
    )
    require_equal("Gaian order ID", order.id, gaian["orderId"])
    require_equal("Gaian deposit address", order.deposit_address, gaian["depositAddress"])
    require_equal(
        "Gaian settlement rail", (148, "USDC"), (gaian["chainId"], gaian["settlementCurrency"])
    )
    payment_hash = record["payment"]["tx_hash"]
    require_equal("payment transaction hash", payment_hash, gaian["transactionHash"])
    require_equal("payout state", "remainder_returned", record["state"])
    require_equal("payout outcome", "completed", record["outcome"])
    require_equal("Stellar status", "confirmed", record["stellar_status"])
    require_equal("Gaian status", "completed", record["gaian_status"], gaian["statusLabel"])
    require_equal("payout failure reason", None, record["failure_reason"])

    approvals = _recorded_approvals(withdrawal, record, invoice.vop.required_approvals)
    guard = _check_stellar(record, horizon, rail, order, ceiling)
    events = _build_events(saved, gaian, horizon, transcript)
    paid_at = next(event.at for event in events if event.step == payout.PayoutState.COMPLETED)
    if saved.paid_at is not None:
        require_equal("payout completion time", saved.paid_at, paid_at)
    # The current scenario requires a quote recipient. The original CLI export did
    # not persist it, but the verified parseQr for the exact payout QR recorded it.
    saved = replace(
        saved,
        quote=replace(quote, recipient=invoice.vop.bank_details),
        custody_approvals=approvals,
        paid_at=paid_at,
    )
    return PayoutEvidence(saved, approvals, events, guard, Decimal(gaian["exchangeRate"]))


def visible_events(events: Iterable[payout.PayoutEvent]) -> Iterator[payout.PayoutEvent]:
    # The existing API fixture omits the intermediate verify-without-status-change row.
    for event in events:
        if (event.step, event.stellar_status, event.gaian_status) != INTERMEDIATE_VERIFICATION:
            yield event


@dataclass(frozen=True)
class _RecordedRegistry:
    suppliers: tuple[Supplier, ...]

    def list_suppliers(self) -> tuple[Supplier, ...]:
        return self.suppliers


@dataclass(frozen=True)
class ReplayRecording:
    name: str
    lookup: RecordedPayeeLookup
    invoices: list[DemoInvoice]
    matching_invoice: InvoiceRecord
    evidence: PayoutEvidence
    horizon: dict
    withdrawal: dict
    reflector: dict

    @property
    def recorded_at(self) -> datetime:
        at = self.evidence.final.withdrawal_started_at
        assert at is not None
        return at

    @classmethod
    def load(cls, path: Path) -> "ReplayRecording":
        try:
            return cls.from_data(path.stem, json.loads(path.read_bytes(), parse_float=Decimal))
        except ReplayMismatch:
            raise
        except (
            OSError,
            EOFError,
            KeyError,
            TypeError,
            ValueError,
            DecimalException,
            SdkError,
        ) as error:
            raise ReplayMismatch(f"Invalid replay recording {path.name}: {error}") from None

    @classmethod
    def from_data(cls, name: str, data: dict) -> "ReplayRecording":
        lookup = RecordedPayeeLookup(data["payees"])
        suppliers = TypeAdapter(tuple[Supplier, ...]).validate_python(data["registry"]["suppliers"])
        invoices = build_demo_invoices(data["invoices"], lookup, _RecordedRegistry(suppliers))
        match = next((demo.invoice for demo in invoices if demo.invoice.id == "match"), None)
        if match is None:
            raise ReplayMismatch("The recording is missing the matching demo invoice")
        evidence = validate_payout(
            data["payout"],
            data["gaian_status"],
            data["horizon"],
            data["withdrawal"],
            data["transcript"],
            match,
        )
        return cls(
            name,
            lookup,
            invoices,
            match,
            evidence,
            data["horizon"],
            data["withdrawal"],
            data["reflector"],
        )
