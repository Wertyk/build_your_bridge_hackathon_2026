"""Regenerate the demo API fixtures from the Gaian sandbox and TASK-15 recordings."""

import argparse
import json
from decimal import Decimal
from pathlib import Path

from pydantic import TypeAdapter

from countersign.adapters.http.dto import (
    Batch,
    BatchStatus,
    InjectedText,
    Invoice,
    Passport,
    PayoutEvent,
)
from countersign.adapters.http.mapping import (
    map_batch_row,
    map_invoice,
    map_payment_passport,
    map_payout_event,
    map_quote,
)
from countersign.adapters.registry.json_registry import JsonSupplierRegistry
from countersign.adapters.replay.fx import ReplayFxOracle, recorded_fx_results
from countersign.adapters.replay.gaian import RecordedPayeeLookup
from countersign.adapters.replay.invoices import build_demo_invoices
from countersign.adapters.replay.recording import validate_payout, visible_events
from countersign.application.build_passport import BuildPaymentPassport
from countersign.domain.batch import InvoiceRecord
from countersign.domain.payout import PayoutState

PROJECT = Path(__file__).resolve().parents[1]
FIXTURES = PROJECT / "tests/fixtures"


def build_invoices() -> tuple[list[Invoice], dict[str, InvoiceRecord]]:
    demo = json.loads((PROJECT / "demo/invoices.json").read_bytes())
    lookup = RecordedPayeeLookup(FIXTURES / "gaian/live/demo-parseqr.json")
    registry = JsonSupplierRegistry(PROJECT / "demo/registry.json")

    invoices = []
    records = {}
    for entry in build_demo_invoices(demo, lookup, registry):
        invoice = entry.invoice
        invoices.append(
            map_invoice(
                invoice_id=invoice.id,
                invoice_hash=invoice.invoice_hash,
                invoice_number=invoice.invoice_number,
                supplier_name=invoice.supplier_name,
                currency=invoice.fiat_currency,
                amount=invoice.fiat_amount,
                received_at=invoice.received_at,
                vop=invoice.vop,
                injected_text=[InjectedText.model_validate(text) for text in entry.injected_text],
            )
        )
        records[invoice.id] = invoice
    return invoices, records


def build_payout_fixtures(invoice: InvoiceRecord) -> tuple[Batch, list[PayoutEvent], Passport]:
    evidence = validate_payout(
        _read_record("api/live/e2e-payout-record.json"),
        _read_record("gaian/live/e2e-order-status.json"),
        _read_record("stellar/live/e2e-transactions.json"),
        _read_record("fystack/live/e2e-withdrawal-status.json"),
        (FIXTURES / "api/live/e2e-cli-transcript.txt").read_text(encoding="utf-8"),
        invoice,
    )
    record = evidence.final
    quote, order, payment = record.quote, record.order, record.payment
    assert quote and order and payment and record.withdrawal_tx_hash
    events = [
        map_payout_event(
            record.id,
            event,
            guard_result=evidence.guard if event.step == PayoutState.XDR_VERIFIED else None,
        )
        for event in visible_events(evidence.events)
    ]
    reflector = ReplayFxOracle(recorded_fx_results(_read_record("reflector/live/simulate.json")))
    passport = BuildPaymentPassport(reflector)(
        record,
        invoice_hash=invoice.invoice_hash,
        vop=invoice.vop,
        approvals=evidence.approvals,
        stellar_source="Horizon testnet",
        gaian_source="Gaian sandbox order status",
        gaian_rate=evidence.gaian_rate,
    )
    reference = (
        f"order {order.id} · vault-tx {payment.tx_hash} · treasury-tx {record.withdrawal_tx_hash}"
        f" · {record.fiat_amount.normalize():f} {record.fiat_currency}"
        f" · {order.settlement_amount:f} USDC · {record.outcome}"
    )
    passport_dto = map_payment_passport(passport, reference)
    batch = Batch(
        id="batch-match",
        invoice_ids=[invoice.id],
        ceiling_usdc=format(record.approved_ceiling, "f"),
        approvals=passport_dto.approvals,
        required_approvals=invoice.vop.required_approvals,
        status=BatchStatus.PAID,
        quote=map_quote(quote),
        payout_id=record.id,
        rows=[map_batch_row(invoice.id, record)],
    )
    return batch, events, passport_dto


def _read_record(path: str) -> dict:
    return json.loads((FIXTURES / path).read_bytes(), parse_float=Decimal)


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

    invoices, records = build_invoices()
    invoice_json = TypeAdapter(list[Invoice]).dump_python(invoices, mode="json", by_alias=True)
    if args.output is not None:
        _write_json(args.output, invoice_json)
        return

    batch, events, passport = build_payout_fixtures(records["match"])
    awaiting_approval = batch.model_copy(
        update={
            "approvals": [],
            "status": BatchStatus.AWAITING_APPROVAL,
            "payout_id": None,
            "rows": [map_batch_row(records["match"].id, None)],
        }
    )
    batch_json = batch.model_dump(mode="json", by_alias=True)
    _write_json(args.output_dir / "invoices.json", invoice_json)
    _write_json(args.output_dir / "batch.json", batch_json)
    _write_json(args.output_dir / "batches.json", [batch_json])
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
