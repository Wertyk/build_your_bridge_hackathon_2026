"""Configured access to Stellar signing and Horizon."""

import re
from dataclasses import dataclass
from decimal import Decimal
from types import TracebackType
from typing import Any, Self, cast

import httpx
from stellar_sdk import StrKey

from countersign.domain.xdr_guard import USDC_ASSET_CODE, ExpectedPayment

from .envelope import SignedPayment, _sign_if_valid


@dataclass(frozen=True)
class Trustline:
    balance: Decimal
    limit: Decimal
    is_authorized: bool


class StellarClient:
    """Synchronous adapter for one Stellar network and USDC issuer."""

    def __init__(
        self,
        *,
        base_url: str,
        network_passphrase: str,
        usdc_issuer: str,
        timeout: float = 10.0,
    ) -> None:
        if not network_passphrase:
            raise ValueError("Stellar network passphrase is required")
        if not StrKey.is_valid_ed25519_public_key(usdc_issuer):
            raise ValueError("Invalid Stellar USDC issuer")
        self._network_passphrase = network_passphrase
        self._usdc_issuer = usdc_issuer
        self._http = httpx.Client(
            base_url=base_url.rstrip("/") + "/",
            timeout=timeout,
            follow_redirects=False,
            trust_env=False,
        )

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        self._http.close()

    def sign_if_valid(
        self, xdr_b64: str, expected: ExpectedPayment, keypair_secret: str
    ) -> SignedPayment:
        if expected.usdc_issuer != self._usdc_issuer:
            raise ValueError("Expected USDC issuer differs from configured issuer")
        return _sign_if_valid(
            xdr_b64, expected, keypair_secret, passphrase=self._network_passphrase
        )

    def trustline(self, account_id: str) -> Trustline | None:
        if not StrKey.is_valid_ed25519_public_key(account_id):
            raise ValueError("Invalid Stellar account ID")
        account = self._http.get(f"accounts/{account_id}").raise_for_status().json()
        for entry in account["balances"]:
            if (
                entry["asset_type"] == "credit_alphanum4"
                and entry["asset_code"] == USDC_ASSET_CODE
                and entry["asset_issuer"] == self._usdc_issuer
            ):
                return Trustline(
                    Decimal(entry["balance"]), Decimal(entry["limit"]), entry["is_authorized"]
                )
        return None

    def balance(self, account_id: str) -> Decimal:
        """Return the vault's USDC balance, or zero when it has no USDC trustline."""
        line = self.trustline(account_id)
        return line.balance if line is not None else Decimal(0)

    def submit(self, signed_xdr: str) -> str:
        """Broadcast a signed envelope and return the hash reported by Horizon."""
        response = self._http.post("transactions", data={"tx": signed_xdr})
        return cast(str, response.raise_for_status().json()["hash"])

    def find_tx(self, tx_hash: str) -> dict[str, Any] | None:
        """Look up a transaction. A Horizon 404 means it is not indexed."""
        if re.fullmatch(r"[a-fA-F0-9]{64}", tx_hash) is None:
            raise ValueError("Invalid Stellar transaction hash")
        response = self._http.get(f"transactions/{tx_hash.lower()}")
        if response.status_code == 404:
            return None
        return cast(dict[str, Any], response.raise_for_status().json())
