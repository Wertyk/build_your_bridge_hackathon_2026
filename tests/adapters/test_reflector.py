import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
import respx
from stellar_sdk import Address, Network, TransactionEnvelope, scval

from countersign.adapters.reflector import ReflectorFxOracle, ReflectorRpcError
from countersign.domain.passport import OracleRate

RECORDING = Path(__file__).resolve().parents[1] / "fixtures/reflector/live/simulate.json"


def test_reflector_simulates_recorded_rates_and_caches_decimals():
    record = json.loads(RECORDING.read_bytes())
    calls = []

    def replay(request):
        body = json.loads(request.content)
        assert body["method"] == "simulateTransaction"
        assert body["jsonrpc"] == "2.0"
        envelope = TransactionEnvelope.from_xdr(
            body["params"]["transaction"], Network.PUBLIC_NETWORK_PASSPHRASE
        )
        assert not envelope.signatures
        (operation,) = envelope.transaction.operations
        invoke = operation.host_function.invoke_contract
        assert invoke.contract_address == Address(record["contract"]).to_xdr_sc_address()
        function = invoke.function_name.sc_symbol.decode()
        args = [scval.to_native(arg) for arg in invoke.args]
        if function == "decimals":
            assert args == []
            key = function
        else:
            assert function == "lastprice"
            ((variant, currency),) = args
            assert variant == "Other"
            key = f"{function}-{currency}"
        calls.append(key)
        return httpx.Response(200, json=record["calls"][key]["response"])

    rates = {
        "PHP": "0.01559310118460",
        "BRL": "0.17507217371529",
        "ARS": "0.00061500613346",
        "PEN": "0.28870473393091",
        "COP": "0.00028453379874",
    }
    at = datetime.fromtimestamp(1796928300, tz=UTC)
    missing = ("VND", "THB", "IDR")
    with respx.mock() as rpc, httpx.Client() as client:
        rpc.post(record["rpc"]).mock(side_effect=replay)
        oracle = ReflectorFxOracle(record["rpc"], record["contract"], client)
        assert {currency: oracle.usd_per_unit(currency) for currency in rates} == {
            currency: OracleRate(Decimal(price), at) for currency, price in rates.items()
        }
        for currency in missing:
            assert oracle.usd_per_unit(currency) is None

    assert calls == ["decimals", *(f"lastprice-{currency}" for currency in (*rates, *missing))]


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(503, text="private response"),
        httpx.Response(200, json={"error": {"message": "private response"}}),
        httpx.Response(200, json={"result": {"error": "private response"}}),
        httpx.Response(200, json={"result": {"results": [{"xdr": "private response"}]}}),
    ],
)
def test_reflector_raises_safe_error_instead_of_reporting_no_rate(response):
    record = json.loads(RECORDING.read_bytes())
    decimals = record["calls"]["decimals"]["response"]
    with respx.mock() as rpc, httpx.Client() as client:
        rpc.post(record["rpc"]).mock(side_effect=[httpx.Response(200, json=decimals), response])
        oracle = ReflectorFxOracle(record["rpc"], record["contract"], client)

        with pytest.raises(ReflectorRpcError, match="simulateTransaction.*lastprice") as error:
            oracle.usd_per_unit("PHP")

    assert "private response" not in str(error.value)
