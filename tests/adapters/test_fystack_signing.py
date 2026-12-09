import pytest

from countersign.adapters.fystack.signing import sign_request

# Independent OpenSSL vectors from docs/source/api/SIGNING-VECTORS.md.
SECRET = "your_api_secret"
TIMESTAMP = "1667836889"
WITHDRAWAL_BODY = (
    b'{"asset_id":"e1f2a3b4-c5d6-4e7f-8a9b-0c1d2e3f4a5b","amount":"1.5",'
    b'"recipient_address":"GBTESTVAULTADDRESSXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX"}'
)
WALLETS_SIGNATURE = (
    "MjQ3ZDQ1ZjA1YWE3OGRlZjI1Yjc0NDFkMzUwMDhkZDM1YzhkNmRjZjM3ZDdhZmNkNTc1OWI1NDEzMGMxYTFlNg=="
)
WITHDRAWAL_SIGNATURE = (
    "NWI5NDQyMDAwZGFiM2E3OTQ5YzNhY2UxM2MzMTQ2YmQwZTM0YzA3MGFjZmQ5M2NmMjExOTU1MzE2N2MwN2ZkYQ=="
)


@pytest.mark.parametrize(
    ("method", "path", "body", "signature"),
    [
        ("GET", "/api/v1/workspaces/your_workspace_id/wallets", b"", WALLETS_SIGNATURE),
        (
            "POST",
            "/api/v1/wallets/wallet_123/request-withdrawal",
            WITHDRAWAL_BODY,
            WITHDRAWAL_SIGNATURE,
        ),
    ],
    ids=["empty-body", "withdrawal"],
)
def test_signing_vector(method, path, body, signature):
    assert sign_request(SECRET, method, path, TIMESTAMP, body=body) == signature
