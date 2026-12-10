"""Read the recorded Reflector simulation values without a Soroban client."""

from datetime import UTC, datetime
from decimal import Decimal

from stellar_sdk import scval, xdr

from countersign.domain.passport import OracleRate

from .errors import ReplayMismatch


def recorded_fx_results(simulation: dict) -> dict:
    return {
        name: call["response"]["result"]["results"] for name, call in simulation["calls"].items()
    }


class ReplayFxOracle:
    def __init__(self, responses: dict) -> None:
        self._responses = responses

    def usd_per_unit(self, currency: str) -> OracleRate | None:
        response = self._responses.get(f"lastprice-{currency}")
        if response is None:
            return None

        try:
            (result,) = response
            value = xdr.SCVal.from_xdr(result["xdr"])
            if value.type == xdr.SCValType.SCV_VOID:
                return None

            (scale,) = self._responses["decimals"]
            decimals = scval.from_uint32(xdr.SCVal.from_xdr(scale["xdr"]))
            fields = scval.from_map(value)
            price = scval.from_int128(fields[scval.to_symbol("price")])
            timestamp = scval.from_uint64(fields[scval.to_symbol("timestamp")])
            return OracleRate(
                Decimal(f"{price}e-{decimals}"), datetime.fromtimestamp(timestamp, UTC)
            )
        except (EOFError, KeyError, TypeError, ValueError, OSError, OverflowError) as error:
            raise ReplayMismatch(f"Invalid Reflector recording for {currency}") from error
