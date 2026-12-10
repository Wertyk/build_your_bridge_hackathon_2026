"""Reflector FX rates read from Stellar mainnet via Soroban simulation."""

from datetime import UTC, datetime
from decimal import Decimal
from threading import Lock

import httpx
from stellar_sdk import Account, Network, TransactionBuilder, scval, xdr

from countersign.domain.passport import OracleRate

# Public, unfunded simulation source used by the recorded RPC calls.
_SIMULATION_SOURCE = "GAAZI4TCR3TY5OJHCTJC2A4QSY6CJWJH5IAJTGKIN2ER7LBNVKOCCWN7"


class ReflectorRpcError(RuntimeError):
    """The Reflector simulation failed or returned an unexpected value."""


class ReflectorFxOracle:
    def __init__(self, rpc_url: str, contract_id: str, client: httpx.Client) -> None:
        self._rpc_url = rpc_url
        self._contract_id = contract_id
        self._client = client
        self._decimals: int | None = None
        self._decimals_lock = Lock()

    def usd_per_unit(self, currency: str) -> OracleRate | None:
        decimals = self._read_decimals()
        asset = scval.to_vec([scval.to_symbol("Other"), scval.to_symbol(currency)])
        value = self._simulate("lastprice", asset)
        if value.type == xdr.SCValType.SCV_VOID:
            return None

        try:
            fields = scval.from_map(value)
            price = scval.from_int128(fields[scval.to_symbol("price")])
            timestamp = scval.from_uint64(fields[scval.to_symbol("timestamp")])
            return OracleRate(
                Decimal(f"{price}e-{decimals}"), datetime.fromtimestamp(timestamp, UTC)
            )
        except (KeyError, OSError, OverflowError, ValueError):
            raise ReflectorRpcError(
                "Reflector simulateTransaction returned invalid lastprice data"
            ) from None

    def _read_decimals(self) -> int:
        with self._decimals_lock:
            if self._decimals is None:
                try:
                    self._decimals = scval.from_uint32(self._simulate("decimals"))
                except ValueError:
                    raise ReflectorRpcError(
                        "Reflector simulateTransaction returned invalid decimals data"
                    ) from None
            return self._decimals

    def _simulate(self, function: str, *args: xdr.SCVal) -> xdr.SCVal:
        envelope = (
            TransactionBuilder(Account(_SIMULATION_SOURCE, 0), Network.PUBLIC_NETWORK_PASSPHRASE)
            .append_invoke_contract_function_op(self._contract_id, function, args)
            .add_time_bounds(0, 0)
            .build()
        )
        try:
            response = self._client.post(
                self._rpc_url,
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "simulateTransaction",
                    "params": {"transaction": envelope.to_xdr()},
                },
            ).raise_for_status()
        except httpx.HTTPError:
            raise ReflectorRpcError(
                f"Reflector simulateTransaction HTTP failure for {function}"
            ) from None

        try:
            payload = response.json()
            if "error" in payload:
                raise ReflectorRpcError(f"Reflector simulateTransaction RPC failure for {function}")
            result = payload["result"]
            if "error" in result:
                raise ReflectorRpcError(f"Reflector simulateTransaction failed for {function}")
            (value,) = result["results"]
            return xdr.SCVal.from_xdr(value["xdr"])
        except (AttributeError, EOFError, KeyError, TypeError, ValueError):
            raise ReflectorRpcError(
                f"Reflector simulateTransaction returned invalid data for {function}"
            ) from None
