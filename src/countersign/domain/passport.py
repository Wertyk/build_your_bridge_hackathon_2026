"""Payment evidence and comparison of the Gaian rate with a USD oracle."""

from dataclasses import dataclass
from datetime import datetime
from decimal import ROUND_HALF_EVEN, Context, Decimal
from typing import Literal
from urllib.parse import quote

from countersign.domain.vop import VopResult

_EXPLORER_NETWORKS = {
    "Public Global Stellar Network ; September 2015": "public",
    "Test SDF Network ; September 2015": "testnet",
}


@dataclass(frozen=True)
class OracleRate:
    usd_per_unit: Decimal
    at: datetime

    def __post_init__(self) -> None:
        if not self.usd_per_unit.is_finite() or self.usd_per_unit <= 0:
            raise ValueError("The oracle rate must be finite and positive")
        if self.at.utcoffset() is None:
            raise ValueError("The oracle timestamp must include a time zone")


@dataclass(frozen=True)
class FxComparison:
    """Compare fiat per USDC with fiat per USD, assuming 1 USDC = 1 USD."""

    source: Literal["reflector", "none"]
    oracle_rate: Decimal | None
    gaian_rate: Decimal | None
    spread_bps: Decimal | None
    at: datetime | None

    @classmethod
    def compare(
        cls,
        gaian_rate: Decimal | None,
        oracle: OracleRate | None,
        *,
        effective_rate: Decimal | None = None,
    ) -> "FxComparison":
        compared_rate = gaian_rate if gaian_rate is not None else effective_rate
        if compared_rate is None or not compared_rate.is_finite() or compared_rate <= 0:
            raise ValueError("The exchange rate must be finite and positive")
        if oracle is None:
            return cls("none", None, gaian_rate, None, None)

        oracle_rate = Context(prec=28, rounding=ROUND_HALF_EVEN).divide(
            Decimal(1), oracle.usd_per_unit
        )
        # (Payout rate - oracle) / oracle = payout rate * USD per fiat unit - 1.
        # Allow for the effective rate precision, the i128 oracle price and rounding to bps.
        context = Context(prec=80, rounding=ROUND_HALF_EVEN)
        relative_spread = context.fma(compared_rate, oracle.usd_per_unit, Decimal(-1))
        spread_bps = context.quantize(
            context.multiply(relative_spread, Decimal(10000)), Decimal("0.01")
        )
        return cls("reflector", oracle_rate, gaian_rate, spread_bps, oracle.at)


type ApprovalSource = Literal["countersign", "fystack"]
type ApprovalKind = Literal["batch", "reapproval", "custody"]


@dataclass(frozen=True)
class PassportApproval:
    approver: str
    at: datetime
    source: ApprovalSource
    kind: ApprovalKind
    ceiling_usdc: Decimal | None = None


@dataclass(frozen=True)
class PaymentPassport:
    payout_id: str
    invoice_hash: str
    invoice_number: str
    supplier_name: str
    paid_at: datetime | None
    vop: VopResult
    approvals: tuple[PassportApproval, ...]
    treasury_to_vault_tx: str
    vault_to_gaian_tx: str
    order_id: str
    fiat_amount: Decimal
    fiat_currency: str
    usdc_amount: Decimal
    gaian_rate: Decimal | None
    effective_rate: Decimal
    fx: FxComparison
    stellar_source: str
    gaian_source: str
    memo: str
    network_passphrase: str | None
    holder_name: str | None = None

    @property
    def treasury_to_vault_url(self) -> str | None:
        return self._transaction_url(self.treasury_to_vault_tx)

    @property
    def vault_to_gaian_url(self) -> str | None:
        return self._transaction_url(self.vault_to_gaian_tx)

    def _transaction_url(self, tx_hash: str) -> str | None:
        network = _EXPLORER_NETWORKS.get(self.network_passphrase or "")
        if network is None:
            return None
        return f"https://stellar.expert/explorer/{network}/tx/{quote(tx_hash, safe='')}"
