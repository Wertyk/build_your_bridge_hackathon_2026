"""Rebuild the demo invoices using the recorded bank lookup and supplier registry."""

from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256

from countersign.application.ports import SupplierRegistry
from countersign.application.verify_payee import VerifyPayee
from countersign.domain.batch import InvoiceRecord
from countersign.domain.vop import VopOutcome

from .errors import ReplayMismatch
from .gaian import RecordedPayeeLookup

_EXPECTED_OUTCOMES = {
    "match": VopOutcome.MATCH,
    "new_payee": VopOutcome.NEW_PAYEE,
    "details_changed": VopOutcome.DETAILS_CHANGED,
}


@dataclass(frozen=True)
class DemoInvoice:
    invoice: InvoiceRecord
    injected_text: list[dict]


def build_demo_invoices(
    demo: dict, lookup: RecordedPayeeLookup, registry: SupplierRegistry
) -> list[DemoInvoice]:
    verify = VerifyPayee(lookup, registry)
    invoices = []
    for source in demo["invoices"]:
        invoice_id = source["id"]
        recording = source["recording"]
        qr = lookup.qr_for(recording)
        parsed, vop = verify(qr, source["supplierName"])
        expected = _EXPECTED_OUTCOMES[recording]
        if vop.outcome != expected:
            raise ReplayMismatch(
                f"{invoice_id}: expected VoP outcome {expected.name}, got {vop.outcome.name}"
            )
        if parsed.amount is None or parsed.currency_alpha is None:
            raise ReplayMismatch(
                f"{invoice_id}: the recorded QR must provide an amount and currency"
            )
        if parsed.purpose != source["invoiceNumber"]:
            raise ReplayMismatch(
                f"{invoice_id}: the invoice number differs from the recorded QR purpose"
            )
        invoices.append(
            DemoInvoice(
                invoice=InvoiceRecord(
                    id=invoice_id,
                    invoice_hash=sha256(qr.encode("utf-8")).hexdigest(),
                    invoice_number=source["invoiceNumber"],
                    supplier_name=source["supplierName"],
                    qr=qr,
                    fiat_amount=parsed.amount,
                    fiat_currency=parsed.currency_alpha,
                    received_at=datetime.fromisoformat(source["receivedAt"]),
                    vop=vop,
                ),
                injected_text=source["injectedText"],
            )
        )
    return invoices
