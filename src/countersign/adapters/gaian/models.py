"""Fields consumed by the payout flow. Responses retain extra API fields."""

from typing import NotRequired, TypedDict


class ParsedQr(TypedDict):
    isValid: bool
    country: str
    accountNumber: str | None
    beneficiaryName: str | None
    bankName: NotRequired[str | None]
    amount: NotRequired[int | float | None]
    currency: NotRequired[str | None]


class User(TypedDict):
    userId: str
    kycStatus: NotRequired[str]


class KycSubmission(TypedDict):
    kycStatus: str


class Market(TypedDict):
    status: str
    rejectReason: NotRequired[str]
    action: NotRequired[str]


class MarketAccess(TypedDict):
    markets: dict[str, Market]


class Quote(TypedDict):
    quoteId: str
    chainId: int
    expiresAt: str
    fiatAmount: int | float
    fiatCurrency: str
    settlementAmount: str
    settlementCurrency: str
    exchangeRate: str


class OrderState(TypedDict):
    orderId: str
    status: int
    statusLabel: str


class PlacedOrder(OrderState):
    chainId: int
    depositAddress: str
    encodedTransaction: str
    expiresAt: str
    settlementAmount: str
    settlementAmountBaseUnits: str
    settlementCurrency: str
    tokenAddress: str
    memo: NotRequired[str]


class VerifiedOrder(OrderState):
    transactionHash: str
    message: str
    reasonCode: NotRequired[str]


class OrderStatus(OrderState):
    chainId: int
    fiatAmount: int | float
    fiatCurrency: str
    settlementAmount: str
    settlementCurrency: str
    exchangeRate: str
    transactionHash: NotRequired[str]
