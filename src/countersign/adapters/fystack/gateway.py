"""Map the Stellar testnet treasury withdrawal API to the custody port."""

import re
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from countersign.domain.payout import (
    CustodyApproval,
    PolicyDenied,
    Withdrawal,
    WithdrawalRef,
    WithdrawalStatus,
)

from .client import FystackClient, FystackError
from .models import Withdrawal as ProviderWithdrawal

_STELLAR_TESTNET_USDC = "e1f2a3b4-c5d6-4e7f-8a9b-0c1d2e3f4a5b"


def map_withdrawal_approvals(
    rows: list[dict], withdrawal_id: str, *, role: str = "Fystack approver"
) -> tuple[CustodyApproval, ...]:
    timestamps = []
    for row in rows:
        if row.get("status") != "APPROVED":
            continue
        if row.get("withdrawal_id") != withdrawal_id:
            raise ValueError("Fystack approval belongs to a different withdrawal")
        at = datetime.fromisoformat(row["updated_at"])
        if at.utcoffset() is None:
            raise ValueError("Fystack approval timestamp must include a time zone")
        timestamps.append(at.astimezone(UTC))
    times = sorted(timestamps)
    if len(times) <= 1:
        return tuple(CustodyApproval(role=role, at=at) for at in times)
    return tuple(
        CustodyApproval(role=f"{role} {index}", at=at) for index, at in enumerate(times, start=1)
    )


class FystackCustodyGateway:
    def __init__(self, client: FystackClient, *, wallet_id: str, vault_address: str) -> None:
        self._client = client
        self._wallet_id = wallet_id
        self._vault_address = vault_address

    def _check_scope(
        self, response: ProviderWithdrawal, *, allow_missing_ids: bool = False
    ) -> None:
        if response.get("recipient_address") != self._vault_address:
            raise ValueError("Fystack returned a different withdrawal recipient")
        wallet_id = response.get("wallet_id")
        if wallet_id != self._wallet_id and (not allow_missing_ids or "wallet_id" in response):
            raise ValueError("Fystack returned a missing or different withdrawal wallet")
        asset_id = response.get("asset_id")
        if asset_id != _STELLAR_TESTNET_USDC and (not allow_missing_ids or "asset_id" in response):
            raise ValueError("Fystack returned a missing or different withdrawal asset")

    def request_withdrawal(
        self, amount: Decimal, destination: str, idempotency_key: str
    ) -> WithdrawalRef:
        if destination != self._vault_address:
            raise PolicyDenied("Treasury withdrawals must go to the payout vault")
        try:
            UUID(idempotency_key)
        except ValueError:
            raise ValueError("Fystack withdrawal idempotency key must be a UUID") from None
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
        self._check_scope(response, allow_missing_ids=True)
        return WithdrawalRef(response["id"])

    def withdrawal_status(self, ref: WithdrawalRef) -> Withdrawal:
        response = self._client.get_withdrawal_status(self._wallet_id, ref.id)
        self._check_scope(response)
        if response["id"] != ref.id:
            raise ValueError("Fystack returned a different withdrawal ID")
        raw_status = response.get("status")
        try:
            status = WithdrawalStatus(raw_status)
        except ValueError:
            name = repr(raw_status) if isinstance(raw_status, str) else "<missing or invalid>"
            raise ValueError(f"Fystack returned an unknown withdrawal status {name}") from None
        tx = response.get("transaction")
        tx_hash = tx.get("tx_hash") if tx else None
        if tx_hash:
            tx_hash = tx_hash.lower().removeprefix("0x")
            if re.fullmatch(r"[0-9a-f]{64}", tx_hash) is None:
                raise ValueError("Fystack returned an invalid Stellar transaction hash")
        approvals = (
            map_withdrawal_approvals(response.get("withdrawal_approvals", []), ref.id)
            if status == WithdrawalStatus.SUCCESS
            else ()
        )
        return Withdrawal(status=status, tx_hash=tx_hash, approvals=approvals)
