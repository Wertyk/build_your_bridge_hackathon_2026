"""Regenerate the invoice API fixtures from the Gaian sandbox recordings."""

import argparse
import json
from datetime import datetime
from hashlib import sha256
from pathlib import Path

from countersign.adapters.http.dto import InjectedText, Invoice
from countersign.adapters.http.mapping import map_invoice
from countersign.adapters.registry.json_registry import JsonSupplierRegistry
from countersign.adapters.replay.gaian import RecordedPayeeLookup
from countersign.application.verify_payee import VerifyPayee
from countersign.domain.vop import VopOutcome

PROJECT = Path(__file__).resolve().parents[1]
EXPECTED_OUTCOMES = {
    "match": VopOutcome.MATCH,
    "new_payee": VopOutcome.NEW_PAYEE,
    "details_changed": VopOutcome.DETAILS_CHANGED,
}


def build_invoices() -> list[Invoice]:
    demo = json.loads((PROJECT / "demo/invoices.json").read_bytes())
    lookup = RecordedPayeeLookup(PROJECT / "tests/fixtures/gaian/live/demo-parseqr.json")
    verify_payee = VerifyPayee(lookup, JsonSupplierRegistry(PROJECT / "demo/registry.json"))

    invoices = []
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
    return invoices


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=PROJECT / "tests/fixtures/api/invoices.json")
    destination = parser.parse_args().output

    invoices = [invoice.model_dump(mode="json", by_alias=True) for invoice in build_invoices()]
    content = json.dumps(invoices, ensure_ascii=False, indent=2) + "\n"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(content.encode("utf-8"))


if __name__ == "__main__":
    main()
