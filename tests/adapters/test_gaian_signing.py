import pytest

from countersign.adapters.gaian.signing import canonical_json, sign_request

# Independent OpenSSL vectors from docs/source/api/SIGNING-VECTORS.md.
API_KEY = "gaian_pub_xxx"
SECRET = "gaian_secret_xxx"
TIMESTAMP = "1765280000"
QUOTE_BODY = (
    b'{"amount":250000,"chainId":8453,"qrString":"...",'
    b'"settlementCurrency":"USDC","userId":"user_01H8XGJWBWBAQ4ZP"}'
)
QUOTE_SIGNATURE = "sh5m1sm6XD_odGIVU2ZjD786k0WBfs9S1_zIU3-7Vkk="
USER_SIGNATURE = "wb29rll7HCTcBIOYeOr3e-iz_rUo0awfTLfI_vltpGo="
QUERY_SIGNATURE = "uKsuQRoffm-ASCBpQwzF311IdamjIhxmj9E-0n2GEVw="


def test_canonical_json_sorts_only_top_level_and_keeps_unicode():
    payload = {"z": {"z": "Việt Nam", "a": [{"b": 1, "a": 2}]}, "a": "₫"}

    assert canonical_json(payload) == '{"a":"₫","z":{"z":"Việt Nam","a":[{"b":1,"a":2}]}}'.encode()
    assert canonical_json(None) == b""
    assert canonical_json({}) == b"{}"


@pytest.mark.parametrize(
    ("method", "path", "query", "payload", "body", "signature"),
    [
        (
            "POST",
            "/api/v2/quote",
            b"",
            {
                "qrString": "...",
                "amount": 250000,
                "chainId": 8453,
                "settlementCurrency": "USDC",
                "userId": "user_01H8XGJWBWBAQ4ZP",
            },
            QUOTE_BODY,
            QUOTE_SIGNATURE,
        ),
        ("GET", "/api/v2/users/123", b"", None, b"", USER_SIGNATURE),
        ("GET", "/api/v2/orders", b"status=success&page=2", None, b"", QUERY_SIGNATURE),
    ],
    ids=["quote", "empty-body", "raw-query"],
)
def test_signing_vector(method, path, query, payload, body, signature):
    assert canonical_json(payload) == body
    signed = sign_request(
        API_KEY, SECRET, method, path, TIMESTAMP, query=query, body=canonical_json(payload)
    )
    assert signed == signature
    assert signed.endswith("=")
