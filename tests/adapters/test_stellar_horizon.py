from collections.abc import Iterator
from decimal import Decimal
from urllib.parse import parse_qs

import httpx
import pytest
import respx
from stellar_sdk import Keypair, Network

from countersign.adapters.stellar import StellarClient, Trustline

HORIZON = "https://horizon.example"
TX_HASH = "ab" * 32


@pytest.fixture
def issuer() -> str:
    return Keypair.random().public_key


@pytest.fixture
def client(issuer: str) -> Iterator[StellarClient]:
    with StellarClient(
        base_url=HORIZON, network_passphrase=Network.TESTNET_NETWORK_PASSPHRASE, usdc_issuer=issuer
    ) as client:
        yield client


def test_balance_and_trustline_select_configured_usdc_issuer(
    client: StellarClient, issuer: str, respx_mock: respx.MockRouter
) -> None:
    account = Keypair.random().public_key
    route = respx_mock.get(f"{HORIZON}/accounts/{account}").respond(
        json={
            "balances": [
                {"asset_type": "native", "balance": "34.0000000"},
                {
                    "asset_type": "credit_alphanum4",
                    "asset_code": "USDC",
                    "asset_issuer": Keypair.random().public_key,
                    "balance": "99.0000000",
                    "limit": "999.0000000",
                    "is_authorized": True,
                },
                {
                    "asset_type": "credit_alphanum4",
                    "asset_code": "USDC",
                    "asset_issuer": issuer,
                    "balance": "12.3456789",
                    "limit": "200.0000000",
                    "is_authorized": False,
                },
            ]
        }
    )

    assert client.balance(account) == Decimal("12.3456789")
    assert client.trustline(account) == Trustline(Decimal("12.3456789"), Decimal(200), False)
    assert route.call_count == 2


def test_no_usdc_trustline_means_zero_usdc(
    client: StellarClient, respx_mock: respx.MockRouter
) -> None:
    account = Keypair.random().public_key
    respx_mock.get(f"{HORIZON}/accounts/{account}").respond(
        json={"balances": [{"asset_type": "native", "balance": "34.0000000"}]}
    )

    assert client.trustline(account) is None
    assert client.balance(account) == Decimal(0)


def test_missing_account_is_reported_as_horizon_error(
    client: StellarClient, respx_mock: respx.MockRouter
) -> None:
    account = Keypair.random().public_key
    respx_mock.get(f"{HORIZON}/accounts/{account}").respond(status_code=404)

    with pytest.raises(httpx.HTTPStatusError) as error:
        client.trustline(account)
    assert error.value.response.status_code == 404


def test_submit_posts_xdr_as_form_data(client: StellarClient, respx_mock: respx.MockRouter) -> None:
    route = respx_mock.post(f"{HORIZON}/transactions").respond(json={"hash": TX_HASH})
    signed_xdr = "AA+/AA=="

    assert client.submit(signed_xdr) == TX_HASH
    request = route.calls.last.request
    assert request.headers["Content-Type"] == "application/x-www-form-urlencoded"
    assert parse_qs(request.content.decode()) == {"tx": [signed_xdr]}


def test_submit_preserves_timeout_error_without_retry(
    client: StellarClient, respx_mock: respx.MockRouter
) -> None:
    route = respx_mock.post(f"{HORIZON}/transactions").respond(status_code=504)

    with pytest.raises(httpx.HTTPStatusError) as error:
        client.submit("AA+/AA==")

    assert error.value.response.status_code == 504
    assert route.call_count == 1


def test_find_tx_preserves_horizon_record(
    client: StellarClient, respx_mock: respx.MockRouter
) -> None:
    transaction = {"hash": TX_HASH, "successful": False, "ledger": 100}
    route = respx_mock.get(f"{HORIZON}/transactions/{TX_HASH}").respond(json=transaction)

    assert client.find_tx(TX_HASH) == transaction
    assert route.called


@pytest.mark.parametrize("status", [404, 503])
def test_find_tx_distinguishes_not_found_from_horizon_failure(
    status: int, client: StellarClient, respx_mock: respx.MockRouter
) -> None:
    respx_mock.get(f"{HORIZON}/transactions/{TX_HASH}").respond(status_code=status)
    if status == 404:
        assert client.find_tx(TX_HASH) is None
    else:
        with pytest.raises(httpx.HTTPStatusError) as error:
            client.find_tx(TX_HASH)
        assert error.value.response.status_code == status
