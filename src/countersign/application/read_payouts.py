"""Join payout attempts to the invoices and approvals they belong to."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal

from countersign.application.execute_batch import latest_attempts
from countersign.application.ports import BatchRepository, InvoiceRepository, PayoutRepository
from countersign.domain.batch import Batch, InvoiceRecord
from countersign.domain.payout import (
    TERMINAL_OUTCOMES,
    OperatorDecision,
    Payout,
    PayoutState,
    Quote,
    StellarStatus,
)

# Duplicate history uses this prefix for payments without an invoice record.
PAYOUT_HISTORY_PREFIX = "payout:"


@dataclass(frozen=True)
class ReapprovalReview:
    reason: str
    quote: Quote
    funded_usdc: Decimal
    required_approvals: int
    approvals: tuple[OperatorDecision, ...]
    holder_name: str | None


@dataclass(frozen=True)
class ReturnedRemainder:
    usdc: Decimal
    tx_hash: str


@dataclass(frozen=True)
class PayoutContext:
    payout: Payout
    batch: Batch
    invoice: InvoiceRecord

    @property
    def decision(self) -> ReapprovalReview | None:
        payout = self.payout
        if payout.state != PayoutState.NEEDS_REAPPROVAL:
            return None
        quote, reason = payout.quote, payout.failure_reason
        assert quote is not None and reason is not None
        return ReapprovalReview(
            reason=reason,
            quote=quote,
            funded_usdc=payout.funded_amount or payout.approved_ceiling,
            required_approvals=self.batch.required_approvals,
            approvals=tuple(
                vote
                for vote in payout.reapprovals
                if vote.round == payout.reapproval_round and vote.quote_id == quote.id
            ),
            holder_name=quote.recipient_name if payout.bank_holder_changed(quote) else None,
        )

    @property
    def returned_remainder(self) -> ReturnedRemainder | None:
        payout = self.payout
        if payout.state == PayoutState.REMAINDER_RETURNED and payout.remainder is not None:
            return ReturnedRemainder(payout.remainder_due(), payout.remainder.tx_hash)
        return None

    @property
    def batch_approvals(self) -> tuple[tuple[str, datetime], ...]:
        # A standalone CLI withdrawal can be linked later. Its votes came from custody.
        if len(self.batch.invoice_ids) == 1 and self.payout.id != self.batch.id:
            return ()
        return self.batch.approvals


def _has_passport(payout: Payout) -> bool:
    return (
        (payout.outcome or payout.state) == PayoutState.COMPLETED
        and bool(payout.withdrawal_tx_hash and payout.payment and payout.payment.tx_hash)
        and payout.order is not None
    )


def _link_priority(payout: Payout | None) -> int:
    # A newer batch may contain an invoice whose actual payout belongs to an older batch.
    if payout is None:
        return 0
    outcome = payout.outcome or payout.state
    if outcome == PayoutState.COMPLETED:
        return 2
    return int(outcome not in TERMINAL_OUTCOMES)


class ReadPayouts:
    def __init__(
        self,
        invoices: InvoiceRepository,
        batches: BatchRepository,
        payouts: PayoutRepository,
        recorded_payout_ids: Mapping[str, str] | None = None,
    ) -> None:
        self._invoices = invoices
        self._batches = batches
        self._payouts = payouts
        self._recorded_payout_ids = recorded_payout_ids or {}
        self._recorded_batch_ids = {
            payout_id: batch_id for batch_id, payout_id in self._recorded_payout_ids.items()
        }

    def batch_attempts(self, batch: Batch) -> dict[int, Payout]:
        if len(batch.invoice_ids) == 1:
            payout = self._payouts.get(self._recorded_payout_ids.get(batch.id, batch.id))
            if payout is not None:
                return {1: payout}
        return latest_attempts(self._payouts.list_for_batch(batch.id))

    def invoice_links(self) -> dict[str, tuple[str, Payout | None]]:
        links: dict[str, tuple[str, Payout | None]] = {}
        for batch in self._batches.list():
            attempts = self.batch_attempts(batch)
            for position, invoice_id in enumerate(batch.invoice_ids, start=1):
                payout = attempts.get(position)
                previous = links.get(invoice_id)
                if previous is None or _link_priority(payout) > _link_priority(previous[1]):
                    links[invoice_id] = (batch.id, payout)
        return links

    def _context(self, payout: Payout) -> PayoutContext | None:
        batch_id = payout.batch_id or self._recorded_batch_ids.get(payout.id, payout.id)
        batch = self._batches.get(batch_id)
        if batch is None or not 1 <= payout.position <= len(batch.invoice_ids):
            return None
        invoice = self._invoices.get(batch.invoice_ids[payout.position - 1])
        return PayoutContext(payout, batch, invoice) if invoice is not None else None

    def get(self, payout_id: str) -> PayoutContext | None:
        payout = self._payouts.get(payout_id)
        return self._context(payout) if payout is not None else None

    def confirmed_payment_tx_hash(self, payout_id: str) -> str | None:
        """Return the hash only when Stellar confirmed the payment; a signed one may never land."""
        payout = self._payouts.get(payout_id)
        if payout is None or payout.payment is None:
            return None
        return payout.payment.tx_hash if payout.stellar_status == StellarStatus.CONFIRMED else None

    def get_paid(self, payout_id: str) -> PayoutContext | None:
        payout = self._payouts.get(payout_id)
        if payout is None:
            batch = self._batches.get(payout_id)
            if batch is not None and len(batch.invoice_ids) == 1:
                payout = self.batch_attempts(batch).get(1)
        return self._context(payout) if payout is not None and _has_passport(payout) else None

    def list_paid(self) -> list[PayoutContext]:
        paid = [
            context
            for payout in self._payouts.list()
            if _has_passport(payout) and (context := self._context(payout)) is not None
        ]
        earliest = datetime.min.replace(tzinfo=UTC)
        return sorted(paid, key=lambda context: context.payout.paid_at or earliest, reverse=True)
