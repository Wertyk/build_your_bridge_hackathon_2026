"""Validate the selected invoices and save an indicative quote for approval."""

from decimal import Decimal
from uuid import uuid4

from countersign.application.ports import BatchRepository, Clock, InvoiceRepository, OffRampGateway
from countersign.domain.batch import (
    Batch,
    BatchConflict,
    BatchNotFound,
    QuoteMismatch,
    check_batch_ceiling,
)


class CreateBatch:
    def __init__(
        self,
        invoices: InvoiceRepository,
        batches: BatchRepository,
        offramp: OffRampGateway,
        clock: Clock,
        *,
        max_batch_usdc: Decimal,
    ) -> None:
        self._invoices = invoices
        self._batches = batches
        self._offramp = offramp
        self._clock = clock
        self._max_batch_usdc = max_batch_usdc

    def __call__(self, invoice_ids: tuple[str, ...]) -> Batch:
        invoices = []
        for invoice_id in invoice_ids:
            invoice = self._invoices.get(invoice_id)
            if invoice is None:
                raise BatchNotFound("Invoice not found")
            invoices.append(invoice)
        if any(invoice.vop.blocked for invoice in invoices):
            raise BatchConflict("An invoice is blocked by payee verification")

        # Preserve the invoice ID as the batch and payout ID for single-invoice batches.
        batch_id = invoice_ids[0] if len(invoice_ids) == 1 else str(uuid4())
        if self._batches.get(batch_id) is not None:
            raise BatchConflict("A payable batch already exists for this invoice")

        quotes = []
        for invoice in invoices:
            quote = self._offramp.quote(invoice.qr, invoice.fiat_amount, invoice.fiat_currency)
            if (
                (quote.fiat_amount, quote.fiat_currency)
                != (invoice.fiat_amount, invoice.fiat_currency)
                or quote.is_expired(self._clock.now())
                or (quote.recipient is not None and quote.recipient != invoice.vop.bank_details)
            ):
                raise QuoteMismatch("The indicative quote does not match the verified invoice")
            quotes.append(quote)
        batch = Batch.for_approval(
            batch_id=batch_id,
            invoice_ids=invoice_ids,
            quorum=max(invoice.vop.required_approvals for invoice in invoices),
            quotes=tuple(quotes),
        )
        check_batch_ceiling(batch.ceiling_usdc, self._max_batch_usdc)
        if not self._batches.add(batch):
            raise BatchConflict("A payable batch already exists for this invoice")
        return batch
