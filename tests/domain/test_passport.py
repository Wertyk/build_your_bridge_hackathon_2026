from datetime import UTC, datetime
from decimal import Decimal

import pytest

from countersign.domain.passport import FxComparison, OracleRate

AT = datetime(2026, 12, 10, 18, 45, tzinfo=UTC)


@pytest.mark.parametrize(
    ("usd_per_unit", "gaian_rate", "oracle_rate", "spread_bps"),
    [
        pytest.param("0.016", "62.51103125", "62.5", "1.76", id="PHP"),
        pytest.param("0.2", "4.993827", "5", "-12.35", id="BRL"),
        pytest.param("0.03", "33.33335", "33.33333333333333333333333333", "0.00", id="tie"),
        pytest.param("0.01", "1e27", "1e2", "99999999999999999999999990000.00", id="large-spread"),
    ],
)
def test_fx_comparison_spread(usd_per_unit, gaian_rate, oracle_rate, spread_bps):
    comparison = FxComparison.compare(Decimal(gaian_rate), OracleRate(Decimal(usd_per_unit), AT))

    assert comparison.source == "reflector"
    assert comparison.oracle_rate == Decimal(oracle_rate)
    assert comparison.gaian_rate == Decimal(gaian_rate)
    assert str(comparison.spread_bps) == spread_bps
    assert comparison.at == AT


def test_fx_comparison_without_vnd_oracle():
    comparison = FxComparison.compare(Decimal("25804.9999"), None)

    assert comparison == FxComparison(
        source="none", oracle_rate=None, gaian_rate=Decimal("25804.9999"), spread_bps=None, at=None
    )
