from dataclasses import replace
from decimal import Decimal

import pytest

from countersign.domain.xdr_guard import (
    ExpectedPayment,
    ParsedOperation,
    ParsedPayment,
    TimeBounds,
    check_payment,
)

EXPECTED = ExpectedPayment(
    network_passphrase="test network",
    source="vault",
    destination="deposit",
    usdc_issuer="issuer",
    amount=Decimal("10.1234567"),
    memo="order-42",
    expires_at=1_800_000_120,
)
PAYMENT = ParsedOperation(
    kind="payment",
    destination="deposit",
    asset_code="USDC",
    asset_issuer="issuer",
    amount=Decimal("10.1234567"),
)
PARSED = ParsedPayment(
    network_passphrase="test network",
    source="vault",
    operations=(PAYMENT,),
    memo_type="MEMO_TEXT",
    memo="order-42",
    timebounds=TimeBounds(min_time=0, max_time=1_800_000_120),
)


def test_accepts_exact_payment_and_returns_full_checklist() -> None:
    result = check_payment(EXPECTED, PARSED)

    assert result.ok
    assert [(check.name, check.ok) for check in result.checks] == [
        ("network", True),
        ("operation_count", True),
        ("operation_type", True),
        ("source", True),
        ("destination", True),
        ("asset", True),
        ("amount", True),
        ("memo_type", True),
        ("memo", True),
        ("timebounds", True),
    ]
    checks = {check.name: check for check in result.checks}
    assert checks["amount"].actual == checks["amount"].expected == Decimal("10.1234567")
    assert checks["asset"].actual == checks["asset"].expected == ("USDC", "issuer")
    assert checks["timebounds"].expected == EXPECTED.expires_at
    assert checks["timebounds"].actual == PARSED.timebounds


def test_collects_all_failures_without_short_circuiting() -> None:
    tampered = replace(
        PARSED, memo="other order", operations=(replace(PAYMENT, source="other payer"),)
    )
    result = check_payment(EXPECTED, tampered)

    assert not result.ok
    assert {check.name for check in result.checks if not check.ok} == {"source", "memo"}
    assert len(result.checks) == 10


@pytest.mark.parametrize(
    "bounds",
    [None, TimeBounds(0, 0), TimeBounds(100, 99), TimeBounds(-1, 100)],
)
def test_rejects_missing_unbounded_or_invalid_timebounds(bounds: TimeBounds | None) -> None:
    result = check_payment(EXPECTED, replace(PARSED, timebounds=bounds))

    assert [check.name for check in result.checks if not check.ok] == ["timebounds"]


def test_expected_amount_is_not_rounded_to_stroops() -> None:
    expected = replace(EXPECTED, amount=Decimal("10.123456701"))
    result = check_payment(expected, PARSED)

    assert [check.name for check in result.checks if not check.ok] == ["amount"]
