"""Map Gaian payment responses to the payout and payee lookup ports."""

from datetime import datetime
from decimal import Decimal

from countersign.domain.payout import (
    GaianStatus,
    Order,
    OrderRejected,
    OrderStatus,
    Quote,
    VerifyPending,
    VerifyRejected,
)
from countersign.domain.vop import BankDetails

from .client import GaianClient, GaianError
from .models import OrderState

_STELLAR_CHAIN = 148
_USDC = "USDC"


def _check_settlement(chain_id: int, currency: str) -> None:
    if chain_id != _STELLAR_CHAIN or currency != _USDC:
        raise ValueError("Gaian settlement must use Stellar USDC")


def _status(response: OrderState) -> GaianStatus:
    # Gaian's saved fixtures and reference use different numbers for the same labels.
    return GaianStatus(response["statusLabel"].strip().lower())


def _bank_details(response: object) -> BankDetails | None:
    if not isinstance(response, dict):
        return None
    bank_bin = response.get("bankBin")
    account_number = response.get("accountNumber")
    if not isinstance(bank_bin, str) or not bank_bin:
        return None
    if not isinstance(account_number, str) or not account_number:
        return None
    return BankDetails(bank_bin, account_number)


class GaianOffRampGateway:
    def __init__(
        self, client: GaianClient, *, user_id: str | None = None, vault_address: str | None = None
    ) -> None:
        self._client = client
        self._user_id = user_id
        self._vault_address = vault_address

    def parse_qr(self, qr: str) -> tuple[str | None, BankDetails]:
        response = self._client.parse_qr(qr, user_id=self._user_id)
        if response["isValid"] is not True:
            raise ValueError("Gaian rejected the QR")
        details = _bank_details(response)
        if details is None:
            raise ValueError("Gaian did not return valid bank details")
        return response.get("beneficiaryName"), details

    def quote(self, qr: str, fiat_amount: Decimal, fiat_currency: str) -> Quote:
        if not self._user_id or not self._vault_address:
            raise ValueError("Gaian quotes require a verified user and the vault address")
        wire_amount = (
            int(fiat_amount)
            if fiat_amount == fiat_amount.to_integral_value()
            else float(fiat_amount)
        )
        if Decimal(str(wire_amount)) != fiat_amount:
            raise ValueError("Gaian quote amount cannot be represented exactly")
        response = self._client.create_quote(
            qr,
            amount=wire_amount,
            chain_id=_STELLAR_CHAIN,
            settlement_currency=_USDC,
            user_id=self._user_id,
            from_address=self._vault_address,
        )
        _check_settlement(response["chainId"], response["settlementCurrency"])
        qr_info = response.get("qrInfo")
        name = qr_info.get("beneficiaryName") if isinstance(qr_info, dict) else None
        return Quote(
            id=response["quoteId"],
            usdc_amount=Decimal(response["settlementAmount"]),
            fiat_amount=Decimal(str(response["fiatAmount"])),
            fiat_currency=response["fiatCurrency"],
            expires_at=datetime.fromisoformat(response["expiresAt"]),
            recipient=_bank_details(qr_info),
            recipient_name=name.strip() or None if isinstance(name, str) else None,
            rate=Decimal(str(rate)) if (rate := response.get("exchangeRate")) is not None else None,
        )

    def place_order(self, quote_id: str, payer_address: str, idempotency_key: str) -> Order:
        if payer_address != self._vault_address:
            raise ValueError("Gaian order payer must be the configured vault")
        try:
            response = self._client.place_order(quote_id)
        except GaianError as error:
            status = error.status
            if (
                status is not None
                and 400 <= status < 500
                and status not in {408, 409, 429}
                and error.code
            ):
                raise OrderRejected(error.code) from None
            raise
        _check_settlement(response["chainId"], response["settlementCurrency"])
        memo = response.get("memo")
        if not memo:
            raise ValueError("Gaian Stellar order did not return a memo")
        return Order(
            id=response["orderId"],
            deposit_address=response["depositAddress"],
            memo=memo,
            encoded_xdr=response["encodedTransaction"],
            expires_at=datetime.fromisoformat(response["expiresAt"]),
            settlement_amount=Decimal(response["settlementAmount"]),
            status=_status(response),
        )

    def recover_order(
        self, quote_id: str, payer_address: str, idempotency_key: str
    ) -> Order | None:
        # A saved intent with an unknown outcome cannot be resolved by Gaian's public API.
        # None keeps ExecutePayout at the checkpoint without issuing another create request.
        return None

    def verify(self, order_id: str, tx_hash: str) -> None:
        response = self._client.verify_order(order_id, tx_hash)
        if response["orderId"] != order_id or response["transactionHash"] != tx_hash:
            raise ValueError("Gaian verify returned a different order or transaction")
        status = response.get("status")
        if type(status) is not int or status not in (0, 1, 2):
            raise ValueError("Gaian returned an unknown verification status")
        if status == 0:
            raise VerifyPending
        if status == 2:
            raise VerifyRejected(response.get("reasonCode"))

    def order_status(self, order_id: str) -> OrderStatus:
        response = self._client.get_order_status(order_id)
        if response["orderId"] != order_id:
            raise ValueError("Gaian status returned a different order")
        _check_settlement(response["chainId"], response["settlementCurrency"])
        # The status endpoint rounds settlementAmount. Payment terms come from the order.
        return OrderStatus(status=_status(response), tx_hash=response.get("transactionHash"))
