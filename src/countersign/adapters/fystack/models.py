"""Fields from the wallet and withdrawal responses used by Countersign."""

from typing import NotRequired, TypedDict


class Wallet(TypedDict):
    id: str
    name: str
    wallet_type: str


class WalletCreation(TypedDict):
    wallet_id: str
    status: str


class WithdrawalTransaction(TypedDict):
    tx_hash: str


class Withdrawal(TypedDict):
    id: str
    status: str
    amount: str
    recipient_address: str
    asset_id: NotRequired[str]
    wallet_id: NotRequired[str]
    transaction: NotRequired[WithdrawalTransaction | None]
