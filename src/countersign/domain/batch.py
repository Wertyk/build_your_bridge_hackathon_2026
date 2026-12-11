"""Verified invoices and immutable approval records for a payout batch."""

from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal

from countersign.domain.invoice_text import TextSpan
from countersign.domain.payout import Quote, amount, approval_ceiling
from countersign.domain.vop import VopResult

DEFAULT_MAX_BATCH_USDC = Decimal(250)


class BatchNotFound(ValueError):
    """A requested batch or invoice is missing."""


class BatchConflict(ValueError):
    """A batch cannot be created or advanced with the requested terms."""


class QuoteMismatch(ValueError):
    """The indicative quote cannot be used to calculate the approval ceiling."""


class BatchLimitExceeded(ValueError):
    """The batch ceiling exceeds the configured USDC limit."""


def check_batch_ceiling(ceiling: Decimal, maximum: Decimal) -> None:
    if ceiling > maximum:
        raise BatchLimitExceeded(f"The batch ceiling exceeds the limit of {maximum:f} USDC")


@dataclass(frozen=True)
class InvoiceRecord:
    id: str
    invoice_hash: str
    invoice_number: str
    supplier_name: str
    qr: str
    fiat_amount: Decimal
    fiat_currency: str
    received_at: datetime
    vop: VopResult
    annotations: tuple[TextSpan, ...] = ()


@dataclass(frozen=True)
class Batch:
    id: str
    invoice_ids: tuple[str, ...]
    required_approvals: int
    quotes: tuple[Quote, ...]
    ceiling_usdc: Decimal
    approvals: tuple[tuple[str, datetime], ...] = ()

    @property
    def quote(self) -> Quote:
        if len(self.quotes) == 1:
            return self.quotes[0]
        return Quote(
            id=self.id,
            usdc_amount=sum(quote.usdc_amount for quote in self.quotes),
            fiat_amount=sum(quote.fiat_amount for quote in self.quotes),
            fiat_currency=self.quotes[0].fiat_currency,
            expires_at=min(quote.expires_at for quote in self.quotes),
        )

    @classmethod
    def for_approval(
        cls, batch_id: str, invoice_ids: tuple[str, ...], quorum: int, quotes: tuple[Quote, ...]
    ) -> "Batch":
        ceiling = sum((approval_ceiling(quote.usdc_amount) for quote in quotes), Decimal(0))
        return cls(batch_id, invoice_ids, quorum, quotes, amount(ceiling))

    @property
    def approved(self) -> bool:
        return len(self.approvals) >= self.required_approvals

    def approve(self, operator: str, now: datetime) -> "Batch":
        if self.approved or any(name == operator for name, _ in self.approvals):
            return self
        return replace(self, approvals=(*self.approvals, (operator, now)))
