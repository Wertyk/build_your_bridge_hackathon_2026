"""Advance one approved payout through custody, Stellar and Gaian."""

from dataclasses import replace
from datetime import datetime, timedelta
from hashlib import sha256

from countersign.application.ports import (
    Clock,
    CustodyGateway,
    EventPublisher,
    LedgerGateway,
    OffRampGateway,
    PayoutConflict,
    PayoutRepository,
)
from countersign.domain.payout import (
    TERMINAL_OUTCOMES,
    GaianStatus,
    LedgerStatus,
    Order,
    OrderRejected,
    OrderStatus,
    Payout,
    PayoutEvent,
    PayoutRail,
    PayoutState,
    PolicyDenied,
    QuoteExpired,
    SignedTransaction,
    StellarStatus,
    VerifyPending,
    VerifyRejected,
    WithdrawalStatus,
    XdrRejected,
    amount,
)
from countersign.domain.xdr_guard import GuardResult

_WITHDRAWAL_KEY_RETENTION = timedelta(hours=24)
_UNPAID = {GaianStatus.NONE, GaianStatus.PENDING, GaianStatus.AWAITING_DEPOSIT}
_GAIAN_FAILURES = {
    GaianStatus.FAILED: PayoutState.FAILED,
    GaianStatus.CANCELLED: PayoutState.FAILED,
    GaianStatus.EXPIRED: PayoutState.EXPIRED,
}


def payout_event_tx_hash(payout: Payout, step: PayoutState) -> str | None:
    match step:
        case PayoutState.VAULT_FUNDED:
            return payout.withdrawal_tx_hash
        case (
            PayoutState.SIGNED
            | PayoutState.SUBMITTED
            | PayoutState.GAIAN_VERIFIED
            | PayoutState.COMPLETED
            | PayoutState.FAILED
            | PayoutState.EXPIRED
        ):
            return payout.payment.tx_hash if payout.payment else None
        case PayoutState.REMAINDER_RETURNED:
            return payout.remainder.tx_hash if payout.remainder else None
        case _:
            return None


class ExecutePayout:
    def __init__(
        self,
        repository: PayoutRepository,
        custody: CustodyGateway,
        offramp: OffRampGateway,
        ledger: LedgerGateway,
        events: EventPublisher,
        clock: Clock,
        rail: PayoutRail,
    ) -> None:
        self._repository = repository
        self._custody = custody
        self._offramp = offramp
        self._ledger = ledger
        self._events = events
        self._clock = clock
        self._rail = rail

    def _get(self, payout_id: str) -> Payout:
        payout = self._repository.get(payout_id)
        if payout is None:
            raise KeyError(payout_id)
        return payout

    def step(self, payout_id: str) -> Payout:
        """Advance one step, or return the current payout while a provider is pending."""
        return self._step(self._get(payout_id))

    def run(self, payout_id: str) -> Payout:
        """Advance while progress is possible. Retryable errors retain saved checkpoints."""
        payout = self._get(payout_id)
        while True:
            current = self._step(payout)
            # A pending verify yields until the next run even when first saved.
            if current.revision == payout.revision or current.verify_pending:
                return current
            payout = current

    def _step(self, payout: Payout) -> Payout:
        if payout.active_vault and payout.rail != self._rail:
            raise ValueError("Payout rail differs from the saved withdrawal configuration")
        try:
            match payout.state:
                case PayoutState.APPROVED:
                    return self._request_withdrawal(payout)
                case PayoutState.WITHDRAWAL_REQUESTED:
                    return self._await_funding(payout)
                case PayoutState.VAULT_FUNDED:
                    return self._quote(payout)
                case PayoutState.QUOTED:
                    return self._order(payout)
                case PayoutState.ORDERED:
                    return self._check_xdr(payout)
                case PayoutState.XDR_VERIFIED:
                    return self._sign(payout)
                case PayoutState.SIGNED:
                    return self._submit(payout)
                case PayoutState.SUBMITTED:
                    return self._verify(payout)
                case PayoutState.GAIAN_VERIFIED:
                    return self._await_gaian(payout)
                case state if state in TERMINAL_OUTCOMES:
                    return self._return_remainder(payout)
                case _:
                    return payout
        except PayoutConflict:
            # A concurrent worker committed a newer checkpoint.
            return self._get(payout.id)

    def _persist(
        self,
        previous: Payout,
        payout: Payout,
        *,
        message: str | None = None,
        guard_result: GuardResult | None = None,
    ) -> Payout:
        if payout == previous:
            return previous
        saved = self._repository.save(payout)
        if (saved.state, saved.stellar_status, saved.gaian_status) != (
            previous.state,
            previous.stellar_status,
            previous.gaian_status,
        ):
            completed_at = saved.paid_at if saved.state == PayoutState.COMPLETED else None
            self._events.publish(
                saved.id,
                PayoutEvent(
                    step=saved.state,
                    stellar_status=saved.stellar_status,
                    gaian_status=saved.gaian_status,
                    tx_hash=payout_event_tx_hash(saved, saved.state),
                    order_id=saved.order.id if saved.order else None,
                    at=completed_at or self._clock.now(),
                    failure_reason=message or saved.failure_reason,
                    guard_result=guard_result,
                ),
            )
        return saved

    def _move(
        self,
        payout: Payout,
        state: PayoutState,
        *,
        guard_result: GuardResult | None = None,
        **changes: object,
    ) -> Payout:
        return self._persist(payout, payout.transition(state, **changes), guard_result=guard_result)

    def _fail(
        self, payout: Payout, reason: str, *, guard_result: GuardResult | None = None
    ) -> Payout:
        return self._move(
            payout, PayoutState.FAILED, failure_reason=reason, guard_result=guard_result
        )

    def _request_withdrawal(self, payout: Payout) -> Payout:
        now = self._clock.now()
        if payout.withdrawal_started_at is None:
            # Persist the key, request terms and vault claim before making the first request.
            payout = self._persist(
                payout, replace(payout, rail=self._rail, withdrawal_started_at=now)
            )
        elif now >= payout.withdrawal_started_at + _WITHDRAWAL_KEY_RETENTION:
            raise RuntimeError(
                "Withdrawal outcome needs reconciliation after key retention expired"
            )

        try:
            ref = self._custody.request_withdrawal(
                payout.approved_ceiling, self._rail.vault_address, payout.idempotency_key
            )
        except PolicyDenied:
            return self._fail(payout, "Custody policy denied the vault withdrawal")
        return self._move(payout, PayoutState.WITHDRAWAL_REQUESTED, withdrawal_ref=ref)

    def _await_funding(self, payout: Payout) -> Payout:
        assert payout.withdrawal_ref is not None
        withdrawal = self._custody.withdrawal_status(payout.withdrawal_ref)
        if withdrawal.status in {WithdrawalStatus.FAILED, WithdrawalStatus.CANCELLED}:
            return self._fail(payout, f"Custody withdrawal {withdrawal.status.lower()}")
        if withdrawal.status != WithdrawalStatus.SUCCESS or not withdrawal.tx_hash:
            return payout
        if amount(self._ledger.usdc_balance(self._rail.vault_address)) < payout.approved_ceiling:
            return payout
        return self._move(
            payout,
            PayoutState.VAULT_FUNDED,
            withdrawal_tx_hash=withdrawal.tx_hash,
            custody_approvals=withdrawal.approvals,
        )

    def _quote(self, payout: Payout) -> Payout:
        quote = self._offramp.quote(payout.qr, payout.fiat_amount, payout.fiat_currency)
        if quote.is_expired(self._clock.now()):
            return payout
        return self._move(payout, PayoutState.QUOTED, quote=quote)

    def _requote(self, payout: Payout) -> Payout:
        return self._persist(
            payout,
            payout.transition(PayoutState.VAULT_FUNDED, quote=None, order_request_key=None),
            message="Quote expired. Requesting a new price.",
        )

    def _order(self, payout: Payout) -> Payout:
        quote = payout.quote
        assert quote is not None
        key = payout.order_request_key
        if key is None and quote.is_expired(self._clock.now()):
            return self._requote(payout)
        if payout.bank_holder_changed(quote):
            return self._persist(payout, payout.fail_for_holder_change(quote))

        if key is not None:
            order = self._offramp.recover_order(quote.id, self._rail.vault_address, key)
            if order is None:
                if payout.order is None and quote.is_expired(self._clock.now()):
                    # A deposit needs the order response's XDR signed by the vault.
                    # Without a saved order there was no XDR to sign. After quote
                    # expiry we abandon any order that may have been created.
                    return self._fail(
                        payout,
                        "Gaian did not confirm the order before the quote expired. "
                        "No USDC was sent to Gaian; the vault returns it to the treasury.",
                    )
                return payout
        else:
            if quote.recipient is None or quote.recipient != payout.recipient:
                return self._fail(payout, "quote recipient differs from verified payee")
            if not payout.matches_fiat_terms(quote):
                return self._fail(payout, "Quote does not match the approved fiat terms")
            if not payout.accepts_price(quote):
                return self._persist(
                    payout, payout.needs_reapproval("Quote exceeds the approved USDC ceiling")
                )
            funded_amount = payout.funded_amount
            if funded_amount is not None:
                balance = amount(self._ledger.usdc_balance(self._rail.vault_address))
                if quote.usdc_amount > balance:
                    return self._persist(
                        payout, payout.needs_reapproval("Quote exceeds the funded USDC amount")
                    )
                funded_amount = balance

            key = sha256(f"{payout.idempotency_key}\0{quote.id}".encode()).hexdigest()
            payout = self._persist(
                payout,
                replace(payout, order_request_key=key, funded_amount=funded_amount),
            )
            try:
                order = self._offramp.place_order(quote.id, self._rail.vault_address, key)
            except QuoteExpired:
                return self._requote(payout)
            except OrderRejected as rejection:
                return self._fail(payout, str(rejection))
        return self._move(payout, PayoutState.ORDERED, order=order, gaian_status=order.status)

    def _expired_order(self, payout: Payout, order: Order) -> Payout | None:
        if order.status in _GAIAN_FAILURES:
            return self._move(
                payout, _GAIAN_FAILURES[order.status], failure_reason=f"Gaian order {order.status}"
            )
        if self._clock.now() >= order.expires_at:
            return self._move(payout, PayoutState.EXPIRED, failure_reason="Gaian order expired")
        return None

    def _check_xdr(self, payout: Payout) -> Payout:
        assert payout.order is not None and payout.quote is not None
        order = payout.order
        if not payout.accepts_order_amount(order, payout.quote):
            return self._fail(payout, "Order settlement amount differs from the approved quote")
        if ended := self._expired_order(payout, order):
            return ended
        if order.status not in _UNPAID:
            return self._fail(payout, f"Gaian order already reports {order.status}")

        try:
            result = self._ledger.check_xdr(order.encoded_xdr, order.expected_payment(self._rail))
            if not result.ok:
                raise XdrRejected(result)
        except XdrRejected as rejection:
            return self._fail(payout, str(rejection), guard_result=rejection.result)
        return self._move(payout, PayoutState.XDR_VERIFIED, guard_result=result)

    def _sign(self, payout: Payout) -> Payout:
        assert payout.order is not None
        order = payout.order
        if ended := self._expired_order(payout, order):
            return ended
        try:
            signed = self._ledger.sign_if_valid(
                order.encoded_xdr, order.expected_payment(self._rail)
            )
        except XdrRejected as rejection:
            return self._fail(payout, str(rejection), guard_result=rejection.result)
        return self._move(payout, PayoutState.SIGNED, payment=signed)

    def _broadcast(self, signed: SignedTransaction) -> None:
        if self._ledger.submit(signed.xdr) != signed.tx_hash:
            raise RuntimeError("Ledger returned a different transaction hash")

    def _payment_status(self, payout: Payout) -> tuple[LedgerStatus, datetime]:
        assert payout.order is not None and payout.payment is not None
        deadline = min(
            payout.payment.expires_at or payout.order.expires_at, payout.order.expires_at
        )
        return self._ledger.find_transaction(payout.payment.tx_hash, expires_at=deadline), deadline

    def _ledger_failure(self, payout: Payout, status: LedgerStatus) -> Payout:
        if status == LedgerStatus.EXPIRED:
            return self._move(
                payout,
                PayoutState.EXPIRED,
                stellar_status=StellarStatus.EXPIRED,
                failure_reason="Stellar payment expired",
            )
        return self._move(
            payout,
            PayoutState.FAILED,
            stellar_status=StellarStatus.FAILED,
            failure_reason="Stellar rejected the payment",
        )

    def _submit(self, payout: Payout) -> Payout:
        assert payout.payment is not None
        status, deadline = self._payment_status(payout)
        if status in {LedgerStatus.EXPIRED, LedgerStatus.FAILED}:
            return self._ledger_failure(payout, status)
        if status == LedgerStatus.CONFIRMED:
            stellar = StellarStatus.CONFIRMED
        elif self._clock.now() < deadline:
            self._broadcast(payout.payment)
            stellar = StellarStatus.SUBMITTED
        else:
            # A missing hash at expiry can still mean Horizon has not indexed the payment.
            return payout
        return self._move(payout, PayoutState.SUBMITTED, stellar_status=stellar)

    def _gaian_failure(self, payout: Payout, status: OrderStatus) -> Payout | None:
        assert payout.payment is not None
        if status.tx_hash is not None and status.tx_hash != payout.payment.tx_hash:
            return self._move(
                payout,
                PayoutState.FAILED,
                gaian_status=status.status,
                failure_reason="Gaian associated the order with a different transaction",
            )
        if status.status in _GAIAN_FAILURES:
            return self._move(
                payout,
                _GAIAN_FAILURES[status.status],
                gaian_status=status.status,
                failure_reason=f"Gaian payout {status.status}",
            )
        return None

    def _verify(self, payout: Payout) -> Payout:
        assert payout.payment is not None and payout.order is not None
        if payout.stellar_status != StellarStatus.CONFIRMED:
            status, _ = self._payment_status(payout)
            if status in {LedgerStatus.FAILED, LedgerStatus.EXPIRED}:
                return self._ledger_failure(payout, status)
            if status == LedgerStatus.NOT_FOUND:
                return payout
            return self._persist(payout, replace(payout, stellar_status=StellarStatus.CONFIRMED))

        order_status = self._offramp.order_status(payout.order.id)
        if ended := self._gaian_failure(payout, order_status):
            return ended
        if payout.verify_pending or order_status.status in _UNPAID or order_status.tx_hash is None:
            try:
                self._offramp.verify(payout.order.id, payout.payment.tx_hash)
            except VerifyPending:
                return self._persist(payout, replace(payout, verify_pending=True))
            except VerifyRejected as rejection:
                return self._move(
                    payout,
                    PayoutState.FAILED,
                    gaian_status=GaianStatus.FAILED,
                    failure_reason=str(rejection),
                )
        return self._move(payout, PayoutState.GAIAN_VERIFIED, gaian_status=order_status.status)

    def _await_gaian(self, payout: Payout) -> Payout:
        assert payout.order is not None
        status = self._offramp.order_status(payout.order.id)
        if ended := self._gaian_failure(payout, status):
            return ended
        if status.status == GaianStatus.COMPLETED:
            return self._move(
                payout, PayoutState.COMPLETED, gaian_status=status.status, paid_at=self._clock.now()
            )
        return self._persist(payout, replace(payout, gaian_status=status.status))

    def _return_remainder(self, payout: Payout) -> Payout:
        signed = payout.remainder
        if signed is None:
            if payout.state == PayoutState.CANCELLED:
                amount_due = amount(self._ledger.usdc_balance(self._rail.vault_address))
                if not amount_due:
                    return self._move(payout, PayoutState.REMAINDER_RETURNED)
            else:
                amount_due = payout.remainder_due()
                if not amount_due:
                    return self._move(payout, PayoutState.REMAINDER_RETURNED)
                if amount(self._ledger.usdc_balance(self._rail.vault_address)) < amount_due:
                    return payout
            signed = self._ledger.prepare_remainder(amount_due, self._rail.treasury_address)
            return self._persist(payout, replace(payout, remainder=signed))

        status = self._ledger.find_transaction(signed.tx_hash, expires_at=signed.expires_at)
        if status in {LedgerStatus.FAILED, LedgerStatus.EXPIRED}:
            self._persist(payout, replace(payout, remainder=None))
            raise RuntimeError(f"Vault remainder transaction {status}; retry to prepare a new one")
        if status == LedgerStatus.NOT_FOUND:
            if signed.expires_at is not None and self._clock.now() >= signed.expires_at:
                return payout
            self._broadcast(signed)
            if (
                payout.state == PayoutState.CANCELLED
                and self._ledger.find_transaction(signed.tx_hash, expires_at=signed.expires_at)
                != LedgerStatus.CONFIRMED
            ):
                return payout
        return self._move(payout, PayoutState.REMAINDER_RETURNED)
