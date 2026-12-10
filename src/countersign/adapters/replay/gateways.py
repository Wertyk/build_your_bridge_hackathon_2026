"""Supply the recorded provider results to the payout ports without I/O."""

from collections import deque
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from countersign.adapters.stellar.envelope import parse_xdr
from countersign.domain.payout import (
    LedgerStatus,
    Order,
    OrderStatus,
    PayoutState,
    Quote,
    SignedTransaction,
    Withdrawal,
    WithdrawalRef,
    WithdrawalStatus,
    XdrRejected,
)
from countersign.domain.vop import BankDetails
from countersign.domain.xdr_guard import ExpectedPayment, GuardResult, check_payment

from .errors import ReplayMismatch, require_equal
from .recording import ReplayRecording


class ReplayClock:
    def __init__(self, at: datetime) -> None:
        self._at = at

    def now(self) -> datetime:
        return self._at

    def advance_to(self, at: datetime) -> None:
        self._at = max(self._at, at)


class ReplayOffRampGateway:
    def __init__(self, recording: ReplayRecording, clock: ReplayClock) -> None:
        self._lookup = recording.lookup
        self._clock = clock
        self._payout = recording.evidence.final
        events = recording.evidence.events
        self._quote_at = next(event.at for event in events if event.step == PayoutState.QUOTED)
        self._order_at = next(event.at for event in events if event.step == PayoutState.ORDERED)
        self._verify_at = next(
            event.at for event in events if event.step == PayoutState.GAIAN_VERIFIED
        )
        self._statuses = deque(
            event
            for event in events
            if event.step in {PayoutState.GAIAN_VERIFIED, PayoutState.COMPLETED}
        )
        self._before_verify = self._statuses.popleft()
        self._verified = False

    def parse_qr(self, qr: str) -> tuple[str | None, BankDetails]:
        return self._lookup.parse_qr(qr)

    def quote(self, qr: str, fiat_amount: Decimal, fiat_currency: str) -> Quote:
        saved = self._payout
        require_equal("quote QR", saved.qr, qr)
        require_equal("quote fiat amount", saved.fiat_amount, fiat_amount)
        require_equal("quote fiat currency", saved.fiat_currency, fiat_currency)
        assert saved.quote is not None
        self._clock.advance_to(self._quote_at)
        return saved.quote

    def place_order(self, quote_id: str, payer_address: str, idempotency_key: str) -> Order:
        saved = self._payout
        assert saved.quote and saved.rail and saved.order
        require_equal("Gaian quote ID", saved.quote.id, quote_id)
        require_equal("Gaian payer address", saved.rail.vault_address, payer_address)
        require_equal("Gaian order request key", saved.order_request_key, idempotency_key)
        self._clock.advance_to(self._order_at)
        return saved.order

    def recover_order(self, quote_id: str, payer_address: str, idempotency_key: str) -> Order:
        return self.place_order(quote_id, payer_address, idempotency_key)

    def verify(self, order_id: str, tx_hash: str) -> None:
        saved = self._payout
        assert saved.order and saved.payment
        require_equal("Gaian order ID", saved.order.id, order_id)
        require_equal("Gaian payment transaction hash", saved.payment.tx_hash, tx_hash)
        if not self._verified:
            self._clock.advance_to(self._verify_at)
            self._verified = True

    def order_status(self, order_id: str) -> OrderStatus:
        saved = self._payout
        assert saved.order and saved.payment
        require_equal("Gaian order ID", saved.order.id, order_id)
        if not self._verified:
            return OrderStatus(self._before_verify.gaian_status)
        # Keep returning the final recorded status after the intermediate responses.
        row = self._statuses.popleft() if len(self._statuses) > 1 else self._statuses[0]
        self._clock.advance_to(row.at)
        return OrderStatus(row.gaian_status, saved.payment.tx_hash)


class ReplayCustodyGateway:
    def __init__(self, recording: ReplayRecording, clock: ReplayClock) -> None:
        self._payout = recording.evidence.final
        self._clock = clock
        self._status = WithdrawalStatus(recording.withdrawal["status"])

    def request_withdrawal(
        self, amount: Decimal, destination: str, idempotency_key: str
    ) -> WithdrawalRef:
        saved = self._payout
        assert saved.rail and saved.withdrawal_ref and saved.withdrawal_started_at
        require_equal("withdrawal amount", saved.approved_ceiling, amount)
        require_equal("withdrawal destination", saved.rail.vault_address, destination)
        require_equal("withdrawal idempotency key", saved.idempotency_key, idempotency_key)
        self._clock.advance_to(saved.withdrawal_started_at)
        return saved.withdrawal_ref

    def withdrawal_status(self, ref: WithdrawalRef) -> Withdrawal:
        saved = self._payout
        require_equal("withdrawal ID", saved.withdrawal_ref, ref)
        return Withdrawal(self._status, saved.withdrawal_tx_hash, saved.custody_approvals)


@dataclass(frozen=True)
class _Transfer:
    tx_hash: str
    at: datetime
    source: str
    destination: str
    amount: Decimal

    @classmethod
    def from_record(cls, row: dict) -> "_Transfer":
        (operation,) = row["operations"]
        return cls(
            row["hash"],
            datetime.fromisoformat(row["created_at"]),
            operation["from"],
            operation["to"],
            Decimal(operation["amount"]),
        )

    def balance_change(self, address: str) -> Decimal:
        if self.destination == address:
            return self.amount
        if self.source == address:
            return -self.amount
        return Decimal(0)


class ReplayLedgerGateway:
    def __init__(self, recording: ReplayRecording, clock: ReplayClock) -> None:
        saved = recording.evidence.final
        assert saved.rail and saved.order and saved.payment and saved.remainder
        self._rail = saved.rail
        self._order = saved.order
        self._remainder = saved.remainder
        self._payment = saved.payment
        self._clock = clock
        self._funding = _Transfer.from_record(recording.horizon["treasury_to_vault"])
        self._payment_transfer = _Transfer.from_record(recording.horizon["vault_to_gaian"])
        self._refund = _Transfer.from_record(recording.horizon["remainder"])
        self._transfers = {
            tx.tx_hash: tx for tx in (self._funding, self._payment_transfer, self._refund)
        }
        self._confirmed = {self._funding.tx_hash}

    def usdc_balance(self, address: str) -> Decimal:
        require_equal("Stellar balance address", self._rail.vault_address, address)
        self._clock.advance_to(self._funding.at)
        return sum(
            (self._transfers[tx_hash].balance_change(address) for tx_hash in self._confirmed),
            start=Decimal(0),
        )

    def check_xdr(self, encoded_xdr: str, expected: ExpectedPayment) -> GuardResult:
        require_equal("Gaian order XDR", self._order.encoded_xdr, encoded_xdr)
        self._clock.advance_to(self._payment_transfer.at)
        return check_payment(expected, parse_xdr(encoded_xdr, self._rail.network_passphrase))

    def sign_if_valid(self, encoded_xdr: str, expected: ExpectedPayment) -> SignedTransaction:
        result = self.check_xdr(encoded_xdr, expected)
        if not result.ok:
            raise XdrRejected(result)
        return self._payment

    def submit(self, signed_xdr: str) -> str:
        for signed in (self._payment, self._remainder):
            if signed.xdr == signed_xdr:
                result = self._transfers[signed.tx_hash]
                if result.tx_hash not in self._confirmed:
                    self._clock.advance_to(result.at)
                    self._confirmed.add(result.tx_hash)
                return result.tx_hash
        raise ReplayMismatch("No recorded Stellar submission for the supplied envelope")

    def find_transaction(self, tx_hash: str, *, expires_at: datetime | None = None) -> LedgerStatus:
        if tx_hash not in self._transfers:
            raise ReplayMismatch("No recorded Stellar transaction for the supplied hash")
        if tx_hash in self._confirmed:
            return LedgerStatus.CONFIRMED
        return LedgerStatus.NOT_FOUND

    def prepare_remainder(self, amount: Decimal, treasury_address: str) -> SignedTransaction:
        require_equal("Stellar remainder amount", self._refund.amount, amount)
        require_equal("Stellar remainder destination", self._refund.destination, treasury_address)
        return self._remainder
