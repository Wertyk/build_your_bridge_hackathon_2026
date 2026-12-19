"""Payout terms, provider references, and the legal payment lifecycle."""

from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from decimal import ROUND_CEILING, Context, Decimal, InvalidOperation
from enum import StrEnum
from typing import NamedTuple

from countersign.domain.vop import BankDetails
from countersign.domain.vop.normalization import normalize_name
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


def approval_ceiling(usdc_amount: Decimal) -> Decimal:
    context = Context(prec=32, rounding=ROUND_CEILING)
    return amount(
        context.quantize(context.multiply(usdc_amount, Decimal("1.02")), _AMOUNT_PRECISION)
    )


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
    CANCELLED = "cancelled"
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
    EXPIRED = "expired"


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


class CustodyApproval(NamedTuple):
    role: str
    at: datetime


class OperatorDecision(NamedTuple):
    operator: str
    at: datetime
    round: int
    quote_id: str
    ceiling_usdc: Decimal | None = None


def _approval_time(at: datetime | str) -> datetime:
    return _utc(datetime.fromisoformat(at) if isinstance(at, str) else at)


def _restore_decision(
    operator: str,
    at: datetime | str,
    round: int,
    quote_id: str,
    ceiling_usdc: Decimal | str | None = None,
) -> OperatorDecision:
    ceiling = Decimal(ceiling_usdc) if ceiling_usdc is not None else None
    return OperatorDecision(operator, _approval_time(at), round, quote_id, ceiling)


@dataclass(frozen=True)
class Withdrawal:
    status: WithdrawalStatus
    tx_hash: str | None = None
    approvals: tuple[CustodyApproval, ...] = ()


@dataclass(frozen=True)
class Quote:
    id: str
    usdc_amount: Decimal
    fiat_amount: Decimal
    fiat_currency: str
    expires_at: datetime
    recipient: BankDetails | None = None
    recipient_name: str | None = None
    rate: Decimal | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "usdc_amount", _positive_amount(self.usdc_amount))
        object.__setattr__(self, "fiat_amount", _positive_amount(self.fiat_amount))
        object.__setattr__(self, "expires_at", _utc(self.expires_at))
        if self.rate is not None and (not self.rate.is_finite() or self.rate <= 0):
            raise ValueError("The quote rate must be finite and positive")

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


TERMINAL_OUTCOMES = frozenset(
    {PayoutState.COMPLETED, PayoutState.FAILED, PayoutState.EXPIRED, PayoutState.CANCELLED}
)
RETRYABLE_OUTCOMES = TERMINAL_OUTCOMES - {PayoutState.COMPLETED}


def stops_polling(step: PayoutState) -> bool:
    # Terminal outcomes may still need a vault refund. A decision hold keeps the vault claimed.
    return step in {PayoutState.REMAINDER_RETURNED, PayoutState.NEEDS_REAPPROVAL}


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
    PayoutState.NEEDS_REAPPROVAL: {PayoutState.VAULT_FUNDED, PayoutState.CANCELLED},
    PayoutState.ORDERED: {PayoutState.XDR_VERIFIED, PayoutState.FAILED, PayoutState.EXPIRED},
    PayoutState.XDR_VERIFIED: {PayoutState.SIGNED, PayoutState.FAILED, PayoutState.EXPIRED},
    PayoutState.SIGNED: {PayoutState.SUBMITTED, PayoutState.FAILED, PayoutState.EXPIRED},
    PayoutState.SUBMITTED: {PayoutState.GAIAN_VERIFIED, PayoutState.FAILED, PayoutState.EXPIRED},
    PayoutState.GAIAN_VERIFIED: {PayoutState.COMPLETED, PayoutState.FAILED, PayoutState.EXPIRED},
    PayoutState.COMPLETED: {PayoutState.REMAINDER_RETURNED},
    PayoutState.FAILED: {PayoutState.REMAINDER_RETURNED},
    PayoutState.EXPIRED: {PayoutState.REMAINDER_RETURNED},
    PayoutState.CANCELLED: {PayoutState.REMAINDER_RETURNED},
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
    verified_name: str | None = None
    # Older SQLite snapshots include this field.
    reapproved_name: str | None = None
    funded_amount: Decimal | None = None
    reapproval_round: int = 0
    reapprovals: tuple[OperatorDecision, ...] = ()
    cancellation: OperatorDecision | None = None
    custody_approvals: tuple[CustodyApproval, ...] = ()
    batch_id: str | None = None
    position: int = 1
    attempt: int = 1
    paid_at: datetime | None = None
    holder_changed: bool = False

    def __post_init__(self) -> None:
        if not self.id.strip() or not self.idempotency_key.strip():
            raise ValueError("A payout ID and idempotency key are required")
        object.__setattr__(self, "fiat_amount", _positive_amount(self.fiat_amount))
        object.__setattr__(self, "approved_ceiling", _positive_amount(self.approved_ceiling))
        if self.withdrawal_started_at is not None:
            object.__setattr__(self, "withdrawal_started_at", _utc(self.withdrawal_started_at))
        if self.paid_at is not None:
            object.__setattr__(self, "paid_at", _utc(self.paid_at))

        # Immutable checkpoint values can also arrive as JSON-decoded scalars and arrays.
        if self.funded_amount is not None:
            object.__setattr__(self, "funded_amount", _positive_amount(Decimal(self.funded_amount)))
        object.__setattr__(
            self,
            "custody_approvals",
            tuple(CustodyApproval(role, _approval_time(at)) for role, at in self.custody_approvals),
        )
        object.__setattr__(
            self, "reapprovals", tuple(_restore_decision(*vote) for vote in self.reapprovals)
        )
        if self.cancellation is not None:
            object.__setattr__(self, "cancellation", _restore_decision(*self.cancellation))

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

    def needs_reapproval(self, reason: str) -> "Payout":
        return self.transition(
            PayoutState.NEEDS_REAPPROVAL,
            reapproval_round=self.reapproval_round + 1,
            failure_reason=reason,
        )

    def _decision_quote(self) -> Quote:
        if (
            self.state != PayoutState.NEEDS_REAPPROVAL
            or self.order_request_key is not None
            or self.order is not None
        ):
            raise InvalidTransition(
                f"Payout is {self.state}; expected needs_reapproval before order"
            )
        if self.quote is None:
            raise InvalidTransition("Payout has no quote to resolve")
        return self.quote

    def require_decision_quote(self, round: int, quote_id: str) -> None:
        if self.reapproval_round != round or self.quote is None or self.quote.id != quote_id:
            raise InvalidTransition(
                "The price changed while this page was open. Review the new quote."
            )

    def reapprove(self, operator: str, at: datetime, required: int) -> "Payout":
        quote = self._decision_quote()
        if self.bank_holder_changed(quote):
            raise InvalidTransition(
                "Bank account holder changed since the check. "
                "Cancel the payout and confirm the account with the supplier."
            )
        voters = {vote.operator for vote in self.reapprovals if vote.round == self.reapproval_round}
        if operator in voters:
            return self

        ceiling = approval_ceiling(quote.usdc_amount)
        vote = OperatorDecision(operator, at, self.reapproval_round, quote.id, ceiling)
        votes = (*self.reapprovals, vote)
        if len(voters) + 1 < required:
            return replace(self, reapprovals=votes)

        return self.transition(
            PayoutState.VAULT_FUNDED,
            funded_amount=self.funded_amount or self.approved_ceiling,
            approved_ceiling=ceiling,
            reapprovals=votes,
            quote=None,
            failure_reason=None,
        )

    def cancel(self, operator: str, at: datetime) -> "Payout":
        quote = self._decision_quote()
        return self.transition(
            PayoutState.CANCELLED,
            cancellation=OperatorDecision(operator, at, self.reapproval_round, quote.id),
            failure_reason=None,
        )

    def account_holder(self, bank_name: str | None) -> str | None:
        return bank_name or (self.quote.recipient_name if self.quote else None)

    def bank_holder_changed(self, quote: Quote) -> bool:
        return bool(
            self.verified_name
            and quote.recipient_name
            and normalize_name(self.verified_name) != normalize_name(quote.recipient_name)
        )

    def fail_for_holder_change(self, quote: Quote) -> "Payout":
        return self.transition(
            PayoutState.FAILED,
            holder_changed=True,
            failure_reason=(
                f"Bank account holder changed since the check: {quote.recipient_name}. "
                "Countersign will not pay this account."
            ),
        )

    def accepts_price(self, quote: Quote) -> bool:
        return quote.usdc_amount <= self.approved_ceiling

    def matches_fiat_terms(self, quote: Quote) -> bool:
        return (quote.fiat_amount, quote.fiat_currency) == (self.fiat_amount, self.fiat_currency)

    def accepts_order_amount(self, order: Order, quote: Quote) -> bool:
        return order.settlement_amount == quote.usdc_amount and self.accepts_price(quote)

    @property
    def refunded_failure(self) -> bool:
        return self.state == PayoutState.REMAINDER_RETURNED and self.outcome in RETRYABLE_OUTCOMES

    def can_retry(self) -> bool:
        return (
            self.refunded_failure
            and not self.holder_changed
            and (
                self.payment is None
                or self.stellar_status in {StellarStatus.FAILED, StellarStatus.EXPIRED}
            )
        )

    def remainder_due(self) -> Decimal:
        if self.withdrawal_tx_hash is None:
            return amount(Decimal(0))
        funded = self.funded_amount or self.approved_ceiling
        if self.stellar_status == StellarStatus.CONFIRMED and self.order is not None:
            return amount(Context(prec=28).subtract(funded, self.order.settlement_amount))
        return funded


@dataclass(frozen=True)
class PayoutEvent:
    step: PayoutState
    stellar_status: StellarStatus
    gaian_status: GaianStatus
    tx_hash: str | None
    order_id: str | None
    at: datetime
    failure_reason: str | None
    # The v1 recordings compare lifecycle fields and carry the guard evidence separately.
    guard_result: GuardResult | None = field(default=None, compare=False)
