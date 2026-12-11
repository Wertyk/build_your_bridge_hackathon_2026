from datetime import UTC, datetime
from decimal import Decimal
from hashlib import sha256

from countersign.adapters.sqlite.batch_repository import SQLiteBatchRepository
from countersign.adapters.sqlite.invoice_repository import SQLiteInvoiceRepository
from countersign.adapters.sqlite.payout_repository import SQLitePayoutRepository
from countersign.domain.batch import Batch, InvoiceRecord
from countersign.domain.payout import Payout
from countersign.domain.qr import generate_vietqr, parse_qr
from countersign.domain.vop import BankDetails, Supplier, verify_payee
from countersign.domain.vop.engine import SeenInvoice, payment_keys

RECIPIENT = BankDetails("970407", "00123456")
SUPPLIER = "Orchid Supply"
AMOUNT = Decimal(79000)


def _qr(purpose):
    return generate_vietqr(
        bank_bin=RECIPIENT.bank_bin,
        account_number=RECIPIENT.account_number,
        amount=AMOUNT,
        purpose=purpose,
    )


def _payout(payout_id, qr, *, batch_id=None):
    return Payout(
        payout_id, f"key-{payout_id}", qr, AMOUNT, "VND", Decimal(3), RECIPIENT, batch_id=batch_id
    )


def _invoice(invoice_id):
    qr = _qr(invoice_id)
    invoice_hash = sha256(qr.encode()).hexdigest()
    return InvoiceRecord(
        invoice_id,
        invoice_hash,
        invoice_id,
        SUPPLIER,
        qr,
        AMOUNT,
        "VND",
        datetime(2026, 12, 10, tzinfo=UTC),
        verify_payee(
            invoice_name=SUPPLIER,
            bank_name=SUPPLIER,
            bank_details=RECIPIENT,
            suppliers=(Supplier(SUPPLIER, (RECIPIENT,)),),
            invoice_hash=invoice_hash,
        ),
    )


def test_seen_keys_includes_standalone_payout_with_no_invoice(tmp_path):
    path = tmp_path / "payouts.sqlite"
    payout = SQLitePayoutRepository(path).save(_payout("cli", _qr("original")))
    invoices = SQLiteInvoiceRepository(path)

    assert invoices.list() == []
    assert invoices.seen_keys() == (
        SeenInvoice(f"payout:{payout.id}", "", payment_keys(parse_qr(payout.qr))),
    )


def test_seen_keys_keeps_invoice_history_in_order_without_counting_batch_payouts(tmp_path):
    path = tmp_path / "payouts.sqlite"
    invoices = SQLiteInvoiceRepository(path)
    first, second = _invoice("single-invoice"), _invoice("batch-invoice")
    for invoice in (first, second):
        assert invoices.add(invoice)
    invoice_history = tuple(
        SeenInvoice(invoice.id, invoice.invoice_hash, payment_keys(parse_qr(invoice.qr)))
        for invoice in (first, second)
    )
    assert invoices.seen_keys() == invoice_history  # Older DB without a payouts table.

    payouts = SQLitePayoutRepository(path)
    assert invoices.seen_keys() == invoice_history
    # Single-invoice payouts reuse the invoice ID instead of setting batch_id.
    payouts.save(_payout(first.id, first.qr))
    batch = Batch(second.id, (second.id,), 1, (), Decimal(3))
    assert SQLiteBatchRepository(path).add(batch)
    payouts.save(_payout("attached-cli", second.qr, batch_id=batch.id))
    assert invoices.seen_keys() == invoice_history

    standalone = tuple(
        payouts.save(_payout(payout_id, _qr(payout_id))) for payout_id in ("cli-b", "cli-a")
    )
    assert invoices.seen_keys() == invoice_history + tuple(
        SeenInvoice(f"payout:{payout.id}", "", payment_keys(parse_qr(payout.qr)))
        for payout in standalone
    )
