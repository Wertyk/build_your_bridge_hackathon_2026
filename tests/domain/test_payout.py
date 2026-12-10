from datetime import UTC, datetime
from decimal import Decimal

import pytest

from countersign.domain.payout import InvalidTransition, Payout, PayoutState, Quote, amount
from countersign.domain.vop import BankDetails

NOW = datetime(2026, 12, 10, tzinfo=UTC)
RECIPIENT = BankDetails("970407", "00123456")
S = PayoutState

TRANSITIONS = {
    S.APPROVED: {S.WITHDRAWAL_REQUESTED, S.FAILED},
    S.WITHDRAWAL_REQUESTED: {S.VAULT_FUNDED, S.FAILED},
    S.VAULT_FUNDED: {S.QUOTED, S.FAILED},
    S.QUOTED: {S.VAULT_FUNDED, S.NEEDS_REAPPROVAL, S.ORDERED, S.FAILED},
    S.NEEDS_REAPPROVAL: {S.VAULT_FUNDED, S.CANCELLED},
    S.ORDERED: {S.XDR_VERIFIED, S.FAILED, S.EXPIRED},
    S.XDR_VERIFIED: {S.SIGNED, S.FAILED, S.EXPIRED},
    S.SIGNED: {S.SUBMITTED, S.FAILED, S.EXPIRED},
    S.SUBMITTED: {S.GAIAN_VERIFIED, S.FAILED, S.EXPIRED},
    S.GAIAN_VERIFIED: {S.COMPLETED, S.FAILED, S.EXPIRED},
    S.COMPLETED: {S.REMAINDER_RETURNED},
    S.FAILED: {S.REMAINDER_RETURNED},
    S.EXPIRED: {S.REMAINDER_RETURNED},
    S.CANCELLED: {S.REMAINDER_RETURNED},
    S.REMAINDER_RETURNED: set(),
}


def test_state_transition_matrix():
    assert set(TRANSITIONS) == set(S)
    for source, allowed in TRANSITIONS.items():
        payout = Payout(
            "payout", "key", "qr", Decimal(150), "VND", Decimal(10), RECIPIENT, state=source
        )
        for target in S:
            if target in allowed:
                assert payout.transition(target).state == target
            else:
                with pytest.raises(InvalidTransition, match=f"{source} → {target}"):
                    payout.transition(target)


def test_quote_at_ceiling_is_allowed_and_expires_at_exact_deadline():
    payout = Payout("payout", "key", "qr", Decimal(150), "VND", Decimal(10), RECIPIENT)
    quote = Quote("quote", Decimal("10.0000000"), payout.fiat_amount, "VND", NOW)
    assert payout.accepts_price(quote)
    assert quote.is_expired(NOW)
    assert not payout.accepts_price(
        Quote("higher", Decimal("10.0000001"), payout.fiat_amount, "VND", NOW)
    )


@pytest.mark.parametrize("value", ["-1", "NaN", "Infinity", "0.00000001"])
def test_amount_does_not_round_invalid_values(value):
    with pytest.raises(ValueError):
        amount(Decimal(value))


def test_decimal_amount_uses_all_seven_places():
    assert str(amount(Decimal("2.50"))) == "2.5000000"
    with pytest.raises(ValueError):
        amount(2.5)


def test_refund_preserves_terminal_outcome():
    payout = Payout("payout", "key", "qr", Decimal(150), "VND", Decimal(10), RECIPIENT)
    failed = payout.transition(S.FAILED, failure_reason="policy denied")
    refunded = failed.transition(S.REMAINDER_RETURNED)
    assert refunded.outcome == S.FAILED
    assert refunded.failure_reason == "policy denied"
