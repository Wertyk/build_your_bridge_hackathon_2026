"""Assemble evidence for a completed payout and compare its FX rate."""

from collections.abc import Sequence
from datetime import datetime
from decimal import Context, Decimal

from countersign.application.ports import FxOracle
from countersign.domain.passport import FxComparison, PaymentPassport
from countersign.domain.payout import Payout, PayoutState
from countersign.domain.vop import VopResult


class BuildPaymentPassport:
    def __init__(self, fx: FxOracle) -> None:
        self._fx = fx

    def __call__(
        self,
        payout: Payout,
        *,
        invoice_hash: str,
        vop: VopResult,
        approvals: Sequence[tuple[str, datetime]],
        stellar_source: str,
        gaian_source: str,
        gaian_rate: Decimal | None = None,
    ) -> PaymentPassport:
        """Use the recorded Gaian rate when supplied, or derive the effective settlement rate."""
        if payout.state != PayoutState.COMPLETED and not (
            payout.state == PayoutState.REMAINDER_RETURNED
            and payout.outcome == PayoutState.COMPLETED
        ):
            raise ValueError("A payment passport requires a completed payout")
        if not payout.withdrawal_tx_hash or payout.payment is None or not payout.payment.tx_hash:
            raise ValueError("A payment passport requires both Stellar transaction hashes")
        if payout.order is None:
            raise ValueError("A payment passport requires a Gaian order")

        usdc_amount = payout.order.settlement_amount
        if gaian_rate is None:
            gaian_rate = Context(prec=28).divide(payout.fiat_amount, usdc_amount)
        return PaymentPassport(
            payout_id=payout.id,
            invoice_hash=invoice_hash,
            vop=vop,
            approvals=tuple(approvals),
            treasury_to_vault_tx=payout.withdrawal_tx_hash,
            vault_to_gaian_tx=payout.payment.tx_hash,
            order_id=payout.order.id,
            fiat_amount=payout.fiat_amount,
            fiat_currency=payout.fiat_currency,
            usdc_amount=usdc_amount,
            gaian_rate=gaian_rate,
            fx=FxComparison.compare(gaian_rate, self._fx.usd_per_unit(payout.fiat_currency)),
            stellar_source=stellar_source,
            gaian_source=gaian_source,
            memo=payout.order.memo,
            network_passphrase=payout.rail.network_passphrase if payout.rail is not None else None,
        )
