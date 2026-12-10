"""Map the Stellar testnet treasury withdrawal API to the custody port."""

import re
from decimal import Decimal

from countersign.domain.payout import PolicyDenied, Withdrawal, WithdrawalRef, WithdrawalStatus

from .client import FystackClient, FystackError
from .models import Withdrawal as ProviderWithdrawal

_STELLAR_TESTNET_USDC = "e1f2a3b4-c5d6-4e7f-8a9b-0c1d2e3f4a5b"


class FystackCustodyGateway:
    def __init__(self, client: FystackClient, *, wallet_id: str, vault_address: str) -> None:
        self._client = client
        self._wallet_id = wallet_id
        self._vault_address = vault_address

    def _check_scope(self, response: ProviderWithdrawal) -> None:
        if response["recipient_address"] != self._vault_address:
            raise ValueError("Fystack returned a different withdrawal recipient")
        if response.get("wallet_id", self._wallet_id) != self._wallet_id:
            raise ValueError("Fystack returned a different withdrawal wallet")
        if response.get("asset_id", _STELLAR_TESTNET_USDC) != _STELLAR_TESTNET_USDC:
            raise ValueError("Fystack returned a different withdrawal asset")

    def request_withdrawal(
        self, amount: Decimal, destination: str, idempotency_key: str
    ) -> WithdrawalRef:
        if destination != self._vault_address:
            raise PolicyDenied("Treasury withdrawals must go to the payout vault")
        try:
            response = self._client.request_withdrawal(
                self._wallet_id,
                asset_id=_STELLAR_TESTNET_USDC,
                amount=format(amount, "f"),
                recipient_address=destination,
                idempotency_key=idempotency_key,
            )
        except FystackError as error:
            if error.status == 403:
                raise PolicyDenied("Fystack policy denied the withdrawal") from None
            raise
        self._check_scope(response)
        return WithdrawalRef(response["id"])

    def withdrawal_status(self, ref: WithdrawalRef) -> Withdrawal:
        response = self._client.get_withdrawal_status(self._wallet_id, ref.id)
        self._check_scope(response)
        if response["id"] != ref.id:
            raise ValueError("Fystack returned a different withdrawal ID")
        tx = response.get("transaction")
        tx_hash = tx.get("tx_hash") if tx else None
        if tx_hash:
            tx_hash = tx_hash.lower().removeprefix("0x")
            if re.fullmatch(r"[0-9a-f]{64}", tx_hash) is None:
                raise ValueError("Fystack returned an invalid Stellar transaction hash")
        return Withdrawal(status=WithdrawalStatus(response["status"]), tx_hash=tx_hash)
