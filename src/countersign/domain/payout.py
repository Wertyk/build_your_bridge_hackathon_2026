"""Payout terms, provider references, and the legal payment lifecycle."""

from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from decimal import Context, Decimal, InvalidOperation
from enum import StrEnum

from countersign.domain.vop import BankDetails
from countersign.domain.xdr_guard import ExpectedPayment, GuardResult

_AMOUNT_PRECISION = Decimal("0.0000001")


def amount(value: Decimal) -> Decimal:
    """Represent exact, nonnegative amounts in seven decimal places."""
    if not isinstance(value, Decimal) or not value.is_finite() or value < 0:
        raise ValueError("Expected a finite nonnegative Decimal amount")
    try:
        normalized = value.quantize(_AMOUNT_PRECISION, context=Context(prec=28))
    except InvalidOperation as error:
        raise ValueError("Amount is out of range") from error
    if normalized != value:
        raise ValueError("Amount exceeds seven decimal places")
    return normalized.copy_abs()


def _positive_amount(value: Decimal) -> Decimal:
    normalized = amount(value)
    if not normalized:
        raise ValueError("Expected a positive amount")
    return normalized


def _utc(value: datetime) -> datetime:
    if value.utcoffset() != timedelta(0):
        raise ValueError("Expected a timezone-aware UTC datetime")
    return value.astimezone(UTC)


class PayoutState(StrEnum):
    APPROVED = "approved"
    WITHDRAWAL_REQUESTED = "withdrawal_requested"
    VAULT_FUNDED = "vault_funded"
    QUOTED = "quoted"
    NEEDS_REAPPROVAL = "needs_reapproval"
    ORDERED = "ordered"
    XDR_VERIFIED = "xdr_verified"
    SIGNED = "signed"
    SUBMITTED = "submitted"
    GAIAN_VERIFIED = "gaian_verified"
    COMPLETED = "completed"
    FAILED = "failed"
    EXPIRED = "expired"
    REMAINDER_RETURNED = "remainder_returned"


class WithdrawalStatus(StrEnum):
    PENDING_APPROVAL = "PENDING_APPROVAL"
    QUEUED = "QUEUED"
    FUNDING_GAS = "FUNDING_GAS"
    PROCESSING = "PROCESSING"
    EXECUTED = "EXECUTED"
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class GaianStatus(StrEnum):
    NONE = "none"
    PENDING = "pending"
    AWAITING_DEPOSIT = "awaiting_deposit"
    PAYMENT_RECEIVED = "payment_received"
    VERIFIED = "verified"
    QUEUED = "queued"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    EXPIRED = "expired"


class StellarStatus(StrEnum):
    NONE = "none"
    SUBMITTED = "submitted"
    CONFIRMED = "confirmed"
    FAILED = "failed"


class LedgerStatus(StrEnum):
    NOT_FOUND = "not_found"
    CONFIRMED = "confirmed"
    FAILED = "failed"
    EXPIRED = "expired"


class InvalidTransition(ValueError):
    """The requested state does not follow the payout's current state."""


class PolicyDenied(ValueError):
    """The withdrawal was definitively refused by the custody policy."""


class QuoteExpired(ValueError):
    """The provider confirms that this quote expired without creating an order."""


class OrderRejected(ValueError):
    """The provider definitively refused to create the order."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(f"Gaian rejected the order: {code}")


class VerifyPending(ValueError):
    """The provider has not verified the payment yet."""


class VerifyRejected(ValueError):
    """The provider found the payment and rejected verification."""

    def __init__(self, reason_code: str | None) -> None:
        self.reason_code = reason_code
        reason = "Gaian rejected payment verification"
        super().__init__(f"{reason}: {reason_code}" if reason_code else reason)


class XdrRejected(ValueError):
    """The guard declined to authorize an envelope for signing."""

    def __init__(self, result: GuardResult) -> None:
        self.result = result
        checks = ", ".join(check.name for check in result.checks if not check.ok)
        super().__init__(f"XDR guard rejected payment: {checks}")


@dataclass(frozen=True)
class PayoutRail:
    vault_address: str
    treasury_address: str
    network_passphrase: str
    usdc_issuer: str

    def __post_init__(self) -> None:
        if not all(
            (self.vault_address, self.treasury_address, self.network_passphrase, self.usdc_issuer)
        ):
            raise ValueError("Payout rail configuration is required")
        if self.vault_address == self.treasury_address:
            raise ValueError("The vault and treasury must have different addresses")


@dataclass(frozen=True)
class WithdrawalRef:
    id: str


@dataclass(frozen=True)
class Withdrawal:
    status: WithdrawalStatus
    tx_hash: str | None = None


@dataclass(frozen=True)
class Quote:
    id: str
    usdc_amount: Decimal
    fiat_amount: Decimal
    fiat_currency: str
    expires_at: datetime
    recipient: BankDetails | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "usdc_amount", _positive_amount(self.usdc_amount))
        object.__setattr__(self, "fiat_amount", _positive_amount(self.fiat_amount))
        object.__setattr__(self, "expires_at", _utc(self.expires_at))

    def is_expired(self, now: datetime) -> bool:
        return _utc(now) >= self.expires_at


@dataclass(frozen=True)
class Order:
    id: str
    deposit_address: str
    memo: str
    encoded_xdr: str
    expires_at: datetime
    settlement_amount: Decimal
    status: GaianStatus = GaianStatus.AWAITING_DEPOSIT

    def __post_init__(self) -> None:
        object.__setattr__(self, "settlement_amount", _positive_amount(self.settlement_amount))
        object.__setattr__(self, "expires_at", _utc(self.expires_at))

    def expected_payment(self, rail: PayoutRail) -> ExpectedPayment:
        return ExpectedPayment(
            network_passphrase=rail.network_passphrase,
            source=rail.vault_address,
            destination=self.deposit_address,
            usdc_issuer=rail.usdc_issuer,
            amount=self.settlement_amount,
            memo=self.memo,
            expires_at=int(self.expires_at.timestamp()),
        )


@dataclass(frozen=True)
class OrderStatus:
    status: GaianStatus
    tx_hash: str | None = None


@dataclass(frozen=True)
class SignedTransaction:
    xdr: str
    tx_hash: str
    expires_at: datetime | None = None

    def __post_init__(self) -> None:
        if self.expires_at is not None:
            object.__setattr__(self, "expires_at", _utc(self.expires_at))


TERMINAL_OUTCOMES = frozenset({PayoutState.COMPLETED, PayoutState.FAILED, PayoutState.EXPIRED})

_TRANSITIONS = {
    PayoutState.APPROVED: {PayoutState.WITHDRAWAL_REQUESTED, PayoutState.FAILED},
    PayoutState.WITHDRAWAL_REQUESTED: {PayoutState.VAULT_FUNDED, PayoutState.FAILED},
    PayoutState.VAULT_FUNDED: {PayoutState.QUOTED, PayoutState.FAILED},
    PayoutState.QUOTED: {
        PayoutState.VAULT_FUNDED,
        PayoutState.NEEDS_REAPPROVAL,
        PayoutState.ORDERED,
        PayoutState.FAILED,
    },
    PayoutState.NEEDS_REAPPROVAL: set(),
    PayoutState.ORDERED: {PayoutState.XDR_VERIFIED, PayoutState.FAILED, PayoutState.EXPIRED},
    PayoutState.XDR_VERIFIED: {PayoutState.SIGNED, PayoutState.FAILED, PayoutState.EXPIRED},
    PayoutState.SIGNED: {PayoutState.SUBMITTED, PayoutState.FAILED, PayoutState.EXPIRED},
    PayoutState.SUBMITTED: {PayoutState.GAIAN_VERIFIED, PayoutState.FAILED, PayoutState.EXPIRED},
    PayoutState.GAIAN_VERIFIED: TERMINAL_OUTCOMES,
    PayoutState.COMPLETED: {PayoutState.REMAINDER_RETURNED},
    PayoutState.FAILED: {PayoutState.REMAINDER_RETURNED},
    PayoutState.EXPIRED: {PayoutState.REMAINDER_RETURNED},
    PayoutState.REMAINDER_RETURNED: set(),
}


@dataclass(frozen=True)
class Payout:
    id: str
    idempotency_key: str
    qr: str
    fiat_amount: Decimal
    fiat_currency: str
    approved_ceiling: Decimal
    recipient: BankDetails
    state: PayoutState = PayoutState.APPROVED
    rail: PayoutRail | None = None
    withdrawal_started_at: datetime | None = None
    withdrawal_ref: WithdrawalRef | None = None
    withdrawal_tx_hash: str | None = None
    quote: Quote | None = None
    order_request_key: str | None = None
    order: Order | None = None
    payment: SignedTransaction | None = None
    remainder: SignedTransaction | None = None
    stellar_status: StellarStatus = StellarStatus.NONE
    gaian_status: GaianStatus = GaianStatus.NONE
    verify_pending: bool = False
    outcome: PayoutState | None = None
    failure_reason: str | None = None
    revision: int = 0

    def __post_init__(self) -> None:
        if not self.id.strip() or not self.idempotency_key.strip():
            raise ValueError("A payout ID and idempotency key are required")
        object.__setattr__(self, "fiat_amount", _positive_amount(self.fiat_amount))
        object.__setattr__(self, "approved_ceiling", _positive_amount(self.approved_ceiling))
        if self.withdrawal_started_at is not None:
            object.__setattr__(self, "withdrawal_started_at", _utc(self.withdrawal_started_at))

    @property
    def active_vault(self) -> str | None:
        if self.rail is not None and self.state != PayoutState.REMAINDER_RETURNED:
            return self.rail.vault_address
        return None

    def transition(self, target: PayoutState, **changes: object) -> "Payout":
        if target not in _TRANSITIONS[self.state]:
            raise InvalidTransition(f"{self.state} → {target}")
        outcome = target if target in TERMINAL_OUTCOMES else self.outcome
        return replace(self, state=target, outcome=outcome, verify_pending=False, **changes)

    def accepts_price(self, quote: Quote) -> bool:
        return quote.usdc_amount <= self.approved_ceiling

    def matches_fiat_terms(self, quote: Quote) -> bool:
        return (quote.fiat_amount, quote.fiat_currency) == (self.fiat_amount, self.fiat_currency)

    def accepts_order_amount(self, order: Order, quote: Quote) -> bool:
        return order.settlement_amount == quote.usdc_amount and self.accepts_price(quote)

    def remainder_due(self) -> Decimal:
        if self.withdrawal_tx_hash is None:
            return amount(Decimal(0))
        if self.stellar_status == StellarStatus.CONFIRMED and self.order is not None:
            return amount(
                Context(prec=28).subtract(self.approved_ceiling, self.order.settlement_amount)
            )
        return self.approved_ceiling


@dataclass(frozen=True)
class PayoutEvent:
    step: PayoutState
    stellar_status: StellarStatus
    gaian_status: GaianStatus
    tx_hash: str | None
    order_id: str | None
    at: datetime
    failure_reason: str | None
