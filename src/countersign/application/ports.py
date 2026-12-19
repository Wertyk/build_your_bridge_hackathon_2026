"""Interfaces used by application use cases to access external capabilities."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Protocol

from countersign.domain.batch import Batch, InvoiceRecord
from countersign.domain.invoice import ExtractedFields
from countersign.domain.invoice_text import TextSpan
from countersign.domain.passport import OracleRate
from countersign.domain.payout import (
    LedgerStatus,
    Order,
    OrderStatus,
    Payout,
    PayoutEvent,
    Quote,
    SignedTransaction,
    Withdrawal,
    WithdrawalRef,
)
from countersign.domain.vop import BankDetails, Supplier, VopOutcome
from countersign.domain.vop.engine import SeenInvoice
from countersign.domain.xdr_guard import ExpectedPayment, GuardResult


class PayeeLookup(Protocol):
    def parse_qr(self, qr: str) -> tuple[str | None, BankDetails]:
        """Return the beneficiary name and bank coordinates resolved by the provider."""
        ...


class SupplierRegistry(Protocol):
    def list_suppliers(self) -> tuple[Supplier, ...]: ...


class QrDecoder(Protocol):
    def decode(self, document: bytes, media_type: str) -> str:
        """Return the sole distinct QR payload in the invoice."""
        ...


class InvoiceFieldExtractor(Protocol):
    def extract(self, document: bytes, media_type: str) -> ExtractedFields | None:
        """Return descriptive fields or None when manual input is needed."""
        ...


class InvoiceTextReader(Protocol):
    def read(self, document: bytes, content_type: str) -> list[TextSpan]:
        """Return the document's text spans with one-based page numbers."""
        ...


class FxOracle(Protocol):
    def usd_per_unit(self, currency: str) -> OracleRate | None:
        """Return USD per unit of fiat, or None when the oracle has no rate."""
        ...


class CustodyGateway(Protocol):
    def request_withdrawal(
        self, amount: Decimal, destination: str, idempotency_key: str
    ) -> WithdrawalRef:
        """Replay the same provider request by key. Raise PolicyDenied for a definitive denial."""
        ...

    def withdrawal_status(self, ref: WithdrawalRef) -> Withdrawal: ...


class OffRampGateway(Protocol):
    def quote(self, qr: str, fiat_amount: Decimal, fiat_currency: str) -> Quote: ...

    def place_order(self, quote_id: str, payer_address: str, idempotency_key: str) -> Order:
        """Send the initial create request. QuoteExpired guarantees no order was created."""
        ...

    def recover_order(
        self, quote_id: str, payer_address: str, idempotency_key: str
    ) -> Order | None:
        """Resolve the stored intent by key or quote. None leaves the outcome open.

        Replay creation only with a provider guarantee of atomic deduplication. Raise
        QuoteExpired only when the provider confirms no order exists or can still be created.
        """
        ...

    def verify(self, order_id: str, tx_hash: str) -> None:
        """Associate the existing payment with the order. Repeats of this pair are safe."""
        ...

    def order_status(self, order_id: str) -> OrderStatus: ...


class LedgerGateway(Protocol):
    def usdc_balance(self, address: str) -> Decimal: ...

    def check_xdr(self, encoded_xdr: str, expected: ExpectedPayment) -> GuardResult:
        """Check the envelope without signing. Raise XdrRejected if it cannot be decoded."""
        ...

    def sign_if_valid(self, encoded_xdr: str, expected: ExpectedPayment) -> SignedTransaction:
        """Recheck the supplied envelope before signing. Raise XdrRejected on rejection."""
        ...

    def submit(self, signed_xdr: str) -> str:
        """Broadcast the immutable envelope. Return its hash on successful ledger inclusion."""
        ...

    def find_transaction(self, tx_hash: str, *, expires_at: datetime | None = None) -> LedgerStatus:
        """Resolve a hash. EXPIRED requires indexed ledgers to have passed its last valid time.

        NOT_FOUND includes indexing lag. FAILED denotes a definitive on-chain failure.
        """
        ...

    def prepare_remainder(self, amount: Decimal, treasury_address: str) -> SignedTransaction:
        """Sign a vault-to-treasury refund without broadcasting it."""
        ...


class PayoutConflict(RuntimeError):
    """The payout revision or idempotency key conflicts with a saved payout."""


class PaymentIdentityConflict(PayoutConflict):
    """The canonical payment intent already has an active payout."""

    def __init__(self, payout_id: str) -> None:
        super().__init__(payout_id)
        self.payout_id = payout_id


class VaultBusy(RuntimeError):
    """A different payout currently owns the vault."""


class PayoutDuplicate(RuntimeError):
    """A standalone payout cannot proceed under the current payment history."""

    def __init__(self, outcome: VopOutcome) -> None:
        super().__init__(outcome)
        self.outcome = outcome


class PayoutRepository(Protocol):
    def get(self, payout_id: str) -> Payout | None: ...

    def get_by_idempotency_key(self, idempotency_key: str) -> Payout | None: ...

    def save(self, payout: Payout) -> Payout:
        """Atomically compare revision, enforce key and active vault uniqueness, and save."""
        ...

    def add_standalone(self, payout: Payout) -> Payout:
        """Check current payment history and reserve a new standalone payout atomically."""
        ...

    def list(self) -> list[Payout]: ...

    def list_for_batch(self, batch_id: str) -> list[Payout]:
        """Return all attempts for the batch in the order they were enqueued."""
        ...

    def get_batch_request(self, batch_id: str, key: str) -> str | None:
        """Return the payout ID originally returned for this batch request."""
        ...

    def enqueue_batch(
        self,
        batch_id: str,
        key: str,
        previous: list[Payout],
        attempts: list[Payout],
        response_id: str,
    ) -> bool:
        """Atomically enqueue attempts and save their response. False on a stale snapshot."""
        ...

    def find_by_withdrawal_id(self, withdrawal_id: str) -> Payout | None: ...

    def find_by_order_id(self, order_id: str) -> Payout | None: ...


class ProviderEventStore(Protocol):
    def add_if_new(self, key: str) -> bool:
        """Claim this event once across concurrent requests and process restarts."""
        ...


class EventPublisher(Protocol):
    def publish(self, payout_id: str, event: PayoutEvent) -> None: ...


class Clock(Protocol):
    def now(self) -> datetime:
        """Return a timezone-aware UTC instant."""
        ...


class InvoiceRepository(Protocol):
    def get(self, invoice_id: str) -> InvoiceRecord | None: ...

    def list(self) -> list[InvoiceRecord]: ...

    def seen_hashes(self) -> set[str]: ...

    def seen_keys(self) -> tuple[SeenInvoice, ...]:
        """Return verified invoice identities in order of ingestion."""
        ...

    def add(self, invoice: InvoiceRecord) -> bool:
        """Save the invoice. Return False if a verified invoice with this hash raced the insert."""
        ...

    def add_checked(self, invoice: InvoiceRecord) -> InvoiceRecord:
        """Recheck duplicate status and store a verified upload atomically."""
        ...


class BatchRepository(Protocol):
    def get(self, batch_id: str) -> Batch | None: ...

    def list(self) -> list[Batch]: ...

    def add(self, batch: Batch) -> bool: ...

    def update(self, previous: Batch, batch: Batch) -> bool:
        """Compare and replace the saved approval snapshot."""
        ...
