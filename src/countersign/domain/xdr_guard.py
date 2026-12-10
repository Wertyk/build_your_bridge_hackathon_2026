"""Verify that a decoded Stellar payment matches its Gaian order."""

from dataclasses import dataclass
from decimal import Decimal

USDC_ASSET_CODE = "USDC"


@dataclass(frozen=True)
class ExpectedPayment:
    """Order and vault policy fields. The expiry is in Unix seconds."""

    network_passphrase: str
    source: str
    destination: str
    usdc_issuer: str
    amount: Decimal
    memo: str
    expires_at: int


@dataclass(frozen=True)
class ParsedOperation:
    kind: str
    source: str | None = None
    destination: str | None = None
    asset_code: str | None = None
    asset_issuer: str | None = None
    amount: Decimal | None = None


@dataclass(frozen=True)
class TimeBounds:
    min_time: int
    max_time: int


@dataclass(frozen=True)
class ParsedPayment:
    """Decoded fields and the network used to interpret the transaction."""

    network_passphrase: str
    source: str
    operations: tuple[ParsedOperation, ...]
    memo_type: str
    memo: str | int | None
    timebounds: TimeBounds | None


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    expected: object
    actual: object


@dataclass(frozen=True)
class GuardResult:
    checks: tuple[Check, ...]

    @property
    def ok(self) -> bool:
        return all(check.ok for check in self.checks)


def _equal(name: str, expected: object, actual: object) -> Check:
    return Check(name, expected == actual, expected, actual)


def check_payment(expected: ExpectedPayment, parsed: ParsedPayment) -> GuardResult:
    """Evaluate every check so callers can display the full decision."""
    count = len(parsed.operations)
    operation = parsed.operations[0] if count == 1 else None
    effective_source = None
    if operation is not None:
        effective_source = parsed.source if operation.source is None else operation.source

    asset = (operation.asset_code, operation.asset_issuer) if operation else None
    amount = operation.amount if operation else None
    amount_ok = (
        amount is not None
        and amount.is_finite()
        and amount > 0
        and expected.amount.is_finite()
        and amount == expected.amount
    )
    bounds = parsed.timebounds
    timebounds_ok = (
        bounds is not None
        and 0 <= bounds.min_time <= bounds.max_time <= expected.expires_at
        and bounds.max_time > 0
    )

    return GuardResult(
        checks=(
            _equal("network", expected.network_passphrase, parsed.network_passphrase),
            _equal("operation_count", 1, count),
            _equal("operation_type", "payment", operation.kind if operation else None),
            _equal("source", (expected.source, expected.source), (parsed.source, effective_source)),
            _equal(
                "destination", expected.destination, operation.destination if operation else None
            ),
            _equal("asset", (USDC_ASSET_CODE, expected.usdc_issuer), asset),
            Check("amount", amount_ok, expected.amount, amount),
            _equal("memo_type", "MEMO_TEXT", parsed.memo_type),
            Check(
                "memo",
                bool(expected.memo) and parsed.memo == expected.memo,
                expected.memo,
                parsed.memo,
            ),
            Check("timebounds", timebounds_ok, expected.expires_at, bounds),
        )
    )
