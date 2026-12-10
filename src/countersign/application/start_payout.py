"""Persist a payout before scheduling any provider actions."""

from countersign.application.ports import (
    BatchRepository,
    InvoiceRepository,
    PayoutConflict,
    PayoutRepository,
)
from countersign.domain.batch import BatchConflict, BatchNotFound
from countersign.domain.payout import Payout


class PaymentIdentityConflict(PayoutConflict):
    """The canonical payment intent already has a payout."""

    def __init__(self, payout_id: str) -> None:
        super().__init__(payout_id)
        self.payout_id = payout_id


class StartPayout:
    def __init__(
        self, batches: BatchRepository, invoices: InvoiceRepository, payouts: PayoutRepository
    ) -> None:
        self._batches = batches
        self._invoices = invoices
        self._payouts = payouts

    def __call__(self, batch_id: str, key: str) -> Payout:
        batch = self._batches.get(batch_id)
        if batch is None:
            raise BatchNotFound("Batch not found")
        if not batch.approved:
            raise BatchConflict("The batch needs approval before payout")
        if len(batch.invoice_ids) != 1:
            raise BatchConflict("Only single-invoice batches can be paid")

        invoice = self._invoices.get(batch.invoice_ids[0])
        if invoice is None:
            raise BatchNotFound("Invoice not found")
        if invoice.vop.blocked:
            raise BatchConflict("The invoice is blocked by payee verification")

        try:
            return self._payouts.save(
                Payout(
                    id=batch.id,
                    idempotency_key=key,
                    qr=invoice.qr,
                    fiat_amount=invoice.fiat_amount,
                    fiat_currency=invoice.fiat_currency,
                    approved_ceiling=batch.ceiling_usdc,
                    recipient=invoice.vop.bank_details,
                )
            )
        except PaymentIdentityConflict as error:
            existing = self._payouts.get(error.payout_id)
            if existing is None:
                raise BatchConflict("The payment intent already has a payout") from None
            return existing
        except PayoutConflict:
            existing = self._payouts.get_by_idempotency_key(key)
            if existing is None or existing.id != batch.id:
                raise BatchConflict("The batch or idempotency key already has a payout") from None
            return existing
