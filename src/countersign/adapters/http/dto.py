"""Wire models for the Countersign UI."""

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    FiniteFloat,
    StringConstraints,
    field_validator,
)
from pydantic.alias_generators import to_camel

from countersign.domain.payout import GaianStatus, PayoutState

Money = Annotated[str, StringConstraints(strict=True, pattern=r"^(0|[1-9][0-9]*)\.[0-9]{7}$")]
Rate = Annotated[str, StringConstraints(strict=True, pattern=r"^(0|[1-9][0-9]*)(\.[0-9]+)?$")]
MaskedIdentifier = Annotated[str, StringConstraints(strict=True, pattern=r"^••••( [!-~]{4})?$")]


class WireModel(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        validate_by_name=True,
        serialize_by_alias=True,
        json_schema_serialization_defaults_required=True,
        extra="forbid",
    )


class ApiMeta(WireModel):
    mode: Literal["live", "replay"]
    network: Literal["testnet"]
    recorded_at: AwareDatetime | None
    recording: str | None


class OperatorIdentity(WireModel):
    name: str


class VopOutcome(StrEnum):
    MATCH = "MATCH"
    CLOSE = "CLOSE"
    NO_MATCH = "NO_MATCH"
    NEW_PAYEE = "NEW_PAYEE"
    DETAILS_CHANGED = "DETAILS_CHANGED"
    DUPLICATE_INVOICE = "DUPLICATE_INVOICE"
    POSSIBLE_DUPLICATE = "POSSIBLE_DUPLICATE"


class DiffSegment(WireModel):
    kind: Literal["equal", "insert", "delete", "replace"]
    text: str


class NameDiff(WireModel):
    invoice: list[DiffSegment]
    bank: list[DiffSegment]


class QrDetails(WireModel):
    bank_bin: Annotated[str, StringConstraints(strict=True, pattern=r"^[0-9]{6}$")]
    account: MaskedIdentifier


class DuplicateWarning(WireModel):
    reason: str
    invoice_url: str | None
    payment_tx_hash: str | None


class VopResult(WireModel):
    outcome: VopOutcome
    required_approvals: int = Field(ge=0)
    blocked: bool
    similarity: float | None = Field(ge=0, le=100)
    invoice_name: str
    bank_name: str | None
    bank_name_supplier: str | None
    bank_name_supplier_account_on_file: bool | None = None
    registered_accounts: list[QrDetails]
    name_diff: NameDiff


class InjectedText(WireModel):
    page: int = Field(ge=1)
    text: str
    ignored: Literal[True] = True


class InvoiceStatus(StrEnum):
    OPEN = "open"
    IN_BATCH = "in_batch"
    PAYING = "paying"
    NEEDS_DECISION = "needs_decision"
    PAID = "paid"
    BLOCKED = "blocked"
    CANCELLED = "cancelled"
    FAILED = "failed"


class SupplierName(WireModel):
    name: str


class Invoice(WireModel):
    id: str
    invoice_hash: str
    invoice_number: str
    supplier_name: str
    status: InvoiceStatus
    batch_id: str | None
    payout_id: str | None
    currency: str
    amount: Money
    qr: QrDetails
    received_at: AwareDatetime
    vop: VopResult
    injected_text: list[InjectedText]
    duplicate_warning: DuplicateWarning | None = None


class Approval(WireModel):
    approver: str
    at: AwareDatetime
    source: Literal["countersign", "fystack"]
    kind: Literal["batch", "reapproval", "custody"]
    ceiling_usdc: Money | None


class Quote(WireModel):
    id: str
    usdc_amount: Money
    fiat_amount: Money
    fiat_currency: str
    expires_at: AwareDatetime


class BatchStatus(StrEnum):
    AWAITING_APPROVAL = "awaiting_approval"
    APPROVED = "approved"
    PAYING = "paying"
    PAID = "paid"
    PARTIALLY_PAID = "partially_paid"
    NEEDS_DECISION = "needs_decision"
    FAILED = "failed"
    CANCELLED = "cancelled"


class BatchCreate(WireModel):
    invoice_ids: list[str] = Field(min_length=1, json_schema_extra={"uniqueItems": True})

    @field_validator("invoice_ids")
    @classmethod
    def validate_unique_invoice_ids(cls, invoice_ids: list[str]) -> list[str]:
        if len(set(invoice_ids)) != len(invoice_ids):
            raise ValueError("Invoice IDs must be unique")
        return invoice_ids


class BatchRow(WireModel):
    invoice_id: str
    payout_id: str | None
    state: PayoutState | None
    outcome: PayoutState | None


class Batch(WireModel):
    id: str
    invoice_ids: list[str]
    ceiling_usdc: Money
    approvals: list[Approval]
    required_approvals: int = Field(ge=0)
    status: BatchStatus
    quote: Quote | None = None
    payout_id: str | None = Field(default=None, description="Latest attempt of the first row.")
    rows: list[BatchRow]


class PayoutStarted(WireModel):
    id: str


class DecisionQuote(WireModel):
    round: int = Field(strict=True, ge=1)
    quote_id: str = Field(strict=True, min_length=1)


class PayoutDecisionRequest(DecisionQuote):
    action: Literal["approve", "cancel"]


class PayoutDecision(WireModel):
    id: str
    state: PayoutState
    ceiling_usdc: Money


class DecisionVote(WireModel):
    operator: str
    at: AwareDatetime


class ReapprovalDetails(DecisionQuote):
    reason: str
    quote_usdc: Money
    quote_expires_at: AwareDatetime
    ceiling_usdc: Money
    ceiling_after_approval_usdc: Money
    funded_usdc: Money
    required_approvals: int
    approvals: list[DecisionVote]
    holder_name: str | None


class PayoutSummary(WireModel):
    id: str
    invoice_id: str
    invoice_number: str
    supplier_name: str
    fiat_amount: Money
    fiat_currency: str
    approved_ceiling_usdc: Money
    state: PayoutState
    outcome: PayoutState | None
    paid_at: AwareDatetime | None
    holder_name: str | None
    decision: ReapprovalDetails | None


class StellarStatus(StrEnum):
    NONE = "none"
    SUBMITTED = "submitted"
    CONFIRMED = "confirmed"
    FAILED = "failed"


class XdrTimeBounds(WireModel):
    min_time: int
    max_time: int


type XdrCheckValue = str | int | tuple[str | None, str | None] | XdrTimeBounds | None


class XdrCheck(WireModel):
    name: str
    ok: bool
    expected: XdrCheckValue
    actual: XdrCheckValue


class PayoutEvent(WireModel):
    payout_id: str
    step: PayoutState
    at: AwareDatetime
    stellar_status: StellarStatus
    gaian_status: GaianStatus
    tx_hash: str | None
    order_id: str | None
    message: str | None
    xdr_checks: list[XdrCheck] | None = None


class Fx(WireModel):
    source: Literal["reflector", "none"]
    rate: Rate | None
    gaian_rate: Rate | None
    effective_rate: Rate
    spread_bps: FiniteFloat | None
    at: AwareDatetime | None


class StatusSources(WireModel):
    stellar: str
    gaian: str


class Passport(WireModel):
    payout_id: str
    invoice_hash: str
    invoice_number: str
    supplier_name: str
    paid_at: AwareDatetime | None
    holder_name: str | None
    vop: VopResult
    approvals: list[Approval]
    treasury_to_vault_tx: str
    vault_to_gaian_tx: str
    order_id: str
    fiat_amount: Money
    fiat_currency: str
    usdc_amount: Money
    fx: Fx
    remainder_usdc: Money | None = None
    remainder_tx: str | None = None
    remainder_url: str | None = None
    status_sources: StatusSources
    reference_line: str
    memo: str | None = Field(default=None, exclude_if=lambda value: value is None)
    treasury_to_vault_url: str | None = Field(default=None, exclude_if=lambda value: value is None)
    vault_to_gaian_url: str | None = Field(default=None, exclude_if=lambda value: value is None)


class PassportSummary(WireModel):
    payout_id: str
    invoice_number: str
    supplier_name: str
    fiat_amount: Money
    fiat_currency: str
    usdc_amount: Money
    paid_at: AwareDatetime | None
    payment_tx_hash: str


class ErrorResponse(WireModel):
    detail: str
