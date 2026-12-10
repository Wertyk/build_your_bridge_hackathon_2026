"""Implement the payout ledger port using the configured Stellar network."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import httpx
from stellar_sdk import Account, Asset, Keypair, TransactionBuilder

from countersign.application.ports import Clock
from countersign.domain.payout import (
    LedgerStatus,
    PayoutRail,
    SignedTransaction,
    XdrRejected,
    amount,
)
from countersign.domain.xdr_guard import (
    USDC_ASSET_CODE,
    Check,
    ExpectedPayment,
    GuardResult,
    ParsedPayment,
    check_payment,
)

from .client import StellarClient
from .envelope import InvalidXdrError, parse_xdr
from .envelope import XdrRejected as EnvelopeRejected

_REFUND_MEMO = "vault remainder"
_REFUND_LIFETIME = timedelta(minutes=2)


class StellarLedgerGateway:
    def __init__(
        self,
        client: StellarClient,
        horizon: httpx.Client,
        rail: PayoutRail,
        vault_secret: str,
        clock: Clock,
    ) -> None:
        if Keypair.from_secret(vault_secret).public_key != rail.vault_address:
            raise ValueError("The vault secret does not match VAULT_PUBLIC")
        Keypair.from_public_key(rail.treasury_address)
        self._client = client
        self._horizon = horizon
        self._rail = rail
        self._vault_secret = vault_secret
        self._clock = clock

    def usdc_balance(self, address: str) -> Decimal:
        return self._client.balance(address)

    def _parse(self, encoded_xdr: str) -> ParsedPayment:
        try:
            return parse_xdr(encoded_xdr, self._rail.network_passphrase)
        except InvalidXdrError:
            raise XdrRejected(GuardResult((Check("xdr", False, "valid envelope", None),))) from None

    def check_xdr(self, encoded_xdr: str, expected: ExpectedPayment) -> GuardResult:
        return check_payment(expected, self._parse(encoded_xdr))

    def sign_if_valid(self, encoded_xdr: str, expected: ExpectedPayment) -> SignedTransaction:
        parsed = self._parse(encoded_xdr)
        bounds = parsed.timebounds
        if bounds is None:
            raise XdrRejected(check_payment(expected, parsed))
        try:
            signed = self._client.sign_if_valid(encoded_xdr, expected, self._vault_secret)
        except EnvelopeRejected as rejection:
            raise XdrRejected(rejection.result) from None
        except InvalidXdrError:
            raise XdrRejected(
                GuardResult((Check("xdr", False, "unsigned envelope", None),))
            ) from None
        expires_at = datetime.fromtimestamp(bounds.max_time, tz=UTC)
        return SignedTransaction(signed.xdr, signed.tx_hash, expires_at)

    def submit(self, signed_xdr: str) -> str:
        return self._client.submit(signed_xdr)

    def _find_indexed_transaction(self, tx_hash: str) -> LedgerStatus:
        tx = self._client.find_tx(tx_hash)
        if tx is None:
            return LedgerStatus.NOT_FOUND
        match tx.get("successful"):
            case True:
                return LedgerStatus.CONFIRMED
            case False:
                return LedgerStatus.FAILED
            case _:
                raise ValueError("Horizon did not report a transaction outcome")

    def find_transaction(self, tx_hash: str, *, expires_at: datetime | None = None) -> LedgerStatus:
        status = self._find_indexed_transaction(tx_hash)
        if status != LedgerStatus.NOT_FOUND or expires_at is None or self._clock.now() < expires_at:
            return status

        response = self._horizon.get("ledgers", params={"order": "desc", "limit": 1})
        records = response.raise_for_status().json()["_embedded"]["records"]
        if not records or datetime.fromisoformat(records[0]["closed_at"]) <= expires_at:
            return LedgerStatus.NOT_FOUND

        # The transaction may have been indexed between the first lookup and the ledger read.
        status = self._find_indexed_transaction(tx_hash)
        return LedgerStatus.EXPIRED if status == LedgerStatus.NOT_FOUND else status

    def prepare_remainder(self, amount_due: Decimal, treasury_address: str) -> SignedTransaction:
        if treasury_address != self._rail.treasury_address:
            raise ValueError("The remainder must go to the configured treasury")
        value = amount(amount_due)
        if not value:
            raise ValueError("A positive remainder is required")

        rail = self._rail
        response = self._horizon.get(f"accounts/{rail.vault_address}").raise_for_status()
        source = Account(rail.vault_address, int(response.json()["sequence"]))
        expires_at = int((self._clock.now() + _REFUND_LIFETIME).timestamp())
        envelope = (
            TransactionBuilder(source, rail.network_passphrase, base_fee=100)
            .add_time_bounds(0, expires_at)
            .add_text_memo(_REFUND_MEMO)
            .append_payment_op(
                treasury_address, Asset(USDC_ASSET_CODE, rail.usdc_issuer), str(value)
            )
            .build()
        )
        expected = ExpectedPayment(
            rail.network_passphrase,
            rail.vault_address,
            treasury_address,
            rail.usdc_issuer,
            value,
            _REFUND_MEMO,
            expires_at,
        )
        return self.sign_if_valid(envelope.to_xdr(), expected)
