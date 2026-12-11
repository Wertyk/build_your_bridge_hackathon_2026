"""Assemble evidence for a completed payout and compare its FX rate."""

from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime
from decimal import ROUND_HALF_EVEN, Context, Decimal

from countersign.application.ports import FxOracle
from countersign.domain.passport import FxComparison, PassportApproval, PaymentPassport
from countersign.domain.payout import CustodyApproval, Payout, PayoutState
from countersign.domain.vop import VopResult


class BuildPaymentPassport:
    def __init__(self, fx: FxOracle) -> None:
        self._fx = fx

    def __call__(
        self,
        payout: Payout,
        *,
        invoice_hash: str,
        invoice_number: str,
        supplier_name: str,
        vop: VopResult,
        approvals: Sequence[tuple[str, datetime] | CustodyApproval],
        batch_ceiling: Decimal,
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
        computed_rate = gaian_rate is None
        rate_context = Context(prec=40, rounding=ROUND_HALF_EVEN)
        if computed_rate:
            gaian_rate = rate_context.divide(payout.fiat_amount, usdc_amount)
        assert gaian_rate is not None
        fx = FxComparison.compare(gaian_rate, self._fx.usd_per_unit(payout.fiat_currency))
        if computed_rate:
            gaian_rate = rate_context.quantize(gaian_rate, Decimal("0.0001"))
            fx = replace(fx, gaian_rate=gaian_rate)
        # Replay projects custody approvals onto its batch so the recorded quorum is visible.
        evidence = []
        for approval in approvals:
            if not isinstance(approval, CustodyApproval):
                name, at = approval
                evidence.append(PassportApproval(name, at, "countersign", "batch", batch_ceiling))
        evidence.extend(
            PassportApproval(
                vote.operator,
                vote.at,
                "countersign",
                "reapproval",
                vote.ceiling_usdc
                if vote.ceiling_usdc is not None
                else (payout.approved_ceiling if vote.round == payout.reapproval_round else None),
            )
            for vote in payout.reapprovals
        )
        evidence.extend(
            PassportApproval(vote.role, vote.at, "fystack", "custody")
            for vote in payout.custody_approvals
        )
        return PaymentPassport(
            payout_id=payout.id,
            invoice_hash=invoice_hash,
            invoice_number=invoice_number,
            supplier_name=supplier_name,
            paid_at=payout.paid_at,
            vop=vop,
            approvals=tuple(sorted(evidence, key=lambda approval: approval.at)),
            treasury_to_vault_tx=payout.withdrawal_tx_hash,
            vault_to_gaian_tx=payout.payment.tx_hash,
            order_id=payout.order.id,
            fiat_amount=payout.fiat_amount,
            fiat_currency=payout.fiat_currency,
            usdc_amount=usdc_amount,
            gaian_rate=gaian_rate,
            fx=fx,
            stellar_source=stellar_source,
            gaian_source=gaian_source,
            memo=payout.order.memo,
            network_passphrase=payout.rail.network_passphrase if payout.rail is not None else None,
        )
