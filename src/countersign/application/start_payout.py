"""Persist approved payout attempts before scheduling any provider actions."""

from dataclasses import replace
from decimal import Decimal
from uuid import NAMESPACE_URL, uuid5

from countersign.application.execute_batch import batch_attempt_ceiling, latest_attempts
from countersign.application.ports import (
    BatchRepository,
    InvoiceRepository,
    PaymentIdentityConflict,
    PayoutConflict,
    PayoutRepository,
)
from countersign.domain.batch import (
    DEFAULT_MAX_BATCH_USDC,
    Batch,
    BatchConflict,
    BatchNotFound,
    InvoiceRecord,
    check_batch_ceiling,
)
from countersign.domain.payout import Payout, StellarStatus, approval_ceiling

__all__ = ["PaymentIdentityConflict", "StartPayout"]


class StartPayout:
    def __init__(
        self,
        batches: BatchRepository,
        invoices: InvoiceRepository,
        payouts: PayoutRepository,
        *,
        max_batch_usdc: Decimal = DEFAULT_MAX_BATCH_USDC,
    ) -> None:
        self._batches = batches
        self._invoices = invoices
        self._payouts = payouts
        self._max_batch_usdc = max_batch_usdc

    def __call__(self, batch_id: str, key: str) -> Payout:
        batch = self._batches.get(batch_id)
        if batch is None:
            raise BatchNotFound("Batch not found")
        if not batch.approved:
            raise BatchConflict("The batch needs approval before payout")
        if len(batch.invoice_ids) != 1:
            return self._start_batch(batch, key)
        return self._start_single(batch, key)

    def _payable_invoice(self, invoice_id: str) -> InvoiceRecord:
        invoice = self._invoices.get(invoice_id)
        if invoice is None:
            raise BatchNotFound("Invoice not found")
        if invoice.vop.blocked:
            raise BatchConflict("The invoice is blocked by payee verification")
        return invoice

    @staticmethod
    def _new_payout(payout_id: str, key: str, invoice: InvoiceRecord, ceiling: Decimal) -> Payout:
        return Payout(
            id=payout_id,
            idempotency_key=key,
            qr=invoice.qr,
            fiat_amount=invoice.fiat_amount,
            fiat_currency=invoice.fiat_currency,
            approved_ceiling=ceiling,
            recipient=invoice.vop.bank_details,
            verified_name=invoice.vop.bank_name,
        )

    def _start_single(self, batch: Batch, key: str) -> Payout:
        invoice = self._payable_invoice(batch.invoice_ids[0])
        if linked := self._payouts.list_for_batch(batch.id):
            existing = linked[0]
            if existing.holder_changed and existing.idempotency_key != key:
                raise BatchConflict(self._retry_block_reason(existing, invoice))
            return existing
        if existing := self._payouts.get(batch.id):
            if existing.idempotency_key != key:
                if existing.holder_changed:
                    raise BatchConflict(self._retry_block_reason(existing, invoice))
                raise BatchConflict("The batch or idempotency key already has a payout")
            return existing
        check_batch_ceiling(batch.ceiling_usdc, self._max_batch_usdc)
        try:
            return self._payouts.save(self._new_payout(batch.id, key, invoice, batch.ceiling_usdc))
        except PaymentIdentityConflict as error:
            return self._attach_cli_payout(batch, error.payout_id)
        except PayoutConflict:
            existing = self._payouts.get_by_idempotency_key(key)
            if existing is None or existing.id != batch.id:
                raise BatchConflict("The batch or idempotency key already has a payout") from None
            return existing

    def _attach_cli_payout(self, batch: Batch, payout_id: str) -> Payout:
        while (existing := self._payouts.get(payout_id)) is not None:
            if existing.batch_id is not None or self._batches.get(existing.id) is not None:
                # Another HTTP batch already owns this attempt.
                return existing
            try:
                return self._payouts.save(replace(existing, batch_id=batch.id))
            except PayoutConflict:
                # The CLI or another request advanced the payout. Retry with its current revision.
                continue
        raise BatchConflict("The payment intent already has a payout")

    def _start_batch(self, batch: Batch, key: str) -> Payout:
        while True:
            if response_id := self._payouts.get_batch_request(batch.id, key):
                return self._saved(response_id)

            previous = self._payouts.list_for_batch(batch.id)
            latest = latest_attempts(previous)
            attempts = self._new_attempts(batch, key, latest)
            if attempts:
                ceiling = batch_attempt_ceiling(batch, latest_attempts(previous + attempts))
                check_batch_ceiling(ceiling, self._max_batch_usdc)
            response_id = (attempts[0] if attempts else latest[1]).id
            try:
                if self._payouts.enqueue_batch(batch.id, key, previous, attempts, response_id):
                    return self._saved(response_id)
            except PaymentIdentityConflict:
                raise BatchConflict("An invoice's payment intent already has a payout") from None
            except PayoutConflict:
                raise BatchConflict("The batch or idempotency key already has a payout") from None

    def _saved(self, payout_id: str) -> Payout:
        payout = self._payouts.get(payout_id)
        assert payout is not None
        return payout

    def _new_attempts(self, batch: Batch, key: str, latest: dict[int, Payout]) -> list[Payout]:
        ceilings = [approval_ceiling(quote.usdc_amount) for quote in batch.quotes]
        if sum(ceilings) > batch.ceiling_usdc:
            raise BatchConflict("The row ceilings exceed the approved batch ceiling")

        attempts = []
        blocked = []
        rows = zip(batch.invoice_ids, ceilings, strict=True)
        for position, (invoice_id, ceiling) in enumerate(rows, start=1):
            previous = latest.get(position)
            if previous is not None and not previous.can_retry():
                if previous.refunded_failure:
                    blocked.append((invoice_id, previous))
                continue
            attempt = previous.attempt + 1 if previous is not None else 1
            invoice = self._payable_invoice(invoice_id)
            row_key = str(uuid5(NAMESPACE_URL, f"urn:countersign:batch-row:{key}:{position}"))
            payout = self._new_payout(f"{batch.id}-{position}-{attempt}", row_key, invoice, ceiling)
            attempts.append(replace(payout, batch_id=batch.id, position=position, attempt=attempt))
        if not attempts and blocked:
            raise BatchConflict(
                " ".join(
                    self._retry_block_reason(payout, self._payable_invoice(invoice_id))
                    for invoice_id, payout in blocked
                )
            )
        return attempts

    @staticmethod
    def _retry_block_reason(payout: Payout, invoice: InvoiceRecord) -> str:
        label = invoice.invoice_number or invoice.id
        if payout.holder_changed:
            return (
                f"{label}: the bank names a different account holder than at the check. "
                "Confirm the account with the supplier through a channel you already trust."
            )
        detail = (
            "was sent to Gaian on Stellar and then failed at Gaian."
            if payout.stellar_status == StellarStatus.CONFIRMED
            else "has a Stellar payment that may have reached Gaian."
        )
        return f"{label} {detail} Reconcile it with Gaian before paying again."
