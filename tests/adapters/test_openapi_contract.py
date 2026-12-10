import asyncio
import json
from pathlib import Path

import httpx
import pytest

from countersign.adapters.http.api_contract import create_contract_app
from countersign.entrypoints.app import create_app

CONTRACT_PATH = Path(__file__).resolve().parents[2] / "openapi.json"
EXPECTED_PATHS = {
    "/api/invoices": "get",
    "/api/invoices/{id}": "get",
    "/api/batches/{id}/approve": "post",
    "/api/batches/{id}/payout": "post",
    "/api/payouts/{id}/events": "get",
    "/api/passports/{id}": "get",
    "/api/passports/{id}/csv": "get",
}


def test_generated_openapi_is_current():
    assert CONTRACT_PATH.is_file(), "Generate OpenAPI with python scripts/export_openapi.py"
    assert (
        json.loads(CONTRACT_PATH.read_text(encoding="utf-8")) == create_contract_app().openapi()
    ), "OpenAPI is stale. Regenerate with python scripts/export_openapi.py"


def test_openapi_documents_registered_accounts_and_public_bank_bin():
    schemas = create_contract_app().openapi()["components"]["schemas"]
    qr_fields = schemas["QrDetails"]["properties"]
    assert qr_fields["bankBin"]["pattern"] == r"^[0-9]{6}$"
    assert qr_fields["account"]["pattern"] == r"^••••( [!-~]{4})?$"

    vop = schemas["VopResult"]
    assert "registeredAccounts" in vop["required"]
    registered_accounts = vop["properties"]["registeredAccounts"]
    assert registered_accounts["type"] == "array"
    assert registered_accounts["items"] == {"$ref": "#/components/schemas/QrDetails"}


async def _request(method, path, headers=None):
    transport = httpx.ASGITransport(app=create_contract_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        return await client.request(method, path, headers=headers)


def test_openapi_documents_the_frontend_routes():
    spec = create_contract_app().openapi()
    paths = spec["paths"]
    assert {path: list(methods) for path, methods in paths.items()} == {
        path: [method] for path, method in EXPECTED_PATHS.items()
    }

    def content(path):
        return paths[path][EXPECTED_PATHS[path]]["responses"]["200"]["content"]

    assert content("/api/invoices")["application/json"]["schema"]["items"] == {
        "$ref": "#/components/schemas/Invoice"
    }
    for path, model in (
        ("/api/invoices/{id}", "Invoice"),
        ("/api/batches/{id}/approve", "Batch"),
        ("/api/batches/{id}/payout", "PayoutStarted"),
        ("/api/passports/{id}", "Passport"),
    ):
        assert content(path) == {
            "application/json": {"schema": {"$ref": f"#/components/schemas/{model}"}}
        }
    assert content("/api/passports/{id}/csv") == {"text/csv": {"schema": {"type": "string"}}}
    assert content("/api/payouts/{id}/events") == {
        "text/event-stream": {
            "schema": {"type": "object", "$ref": "#/components/schemas/PayoutEvent"}
        }
    }
    parameters = paths["/api/batches/{id}/payout"]["post"]["parameters"]
    assert [(p["name"], p["in"], p["required"]) for p in parameters] == [
        ("id", "path", True),
        ("X-Idempotency-Key", "header", True),
    ]

    schemas = spec["components"]["schemas"]
    assert set(schemas["StellarStatus"]["enum"]) == {"none", "submitted", "confirmed", "failed"}
    assert set(schemas["GaianStatus"]["enum"]) == {
        "none",
        "pending",
        "awaiting_deposit",
        "payment_received",
        "verified",
        "queued",
        "processing",
        "completed",
        "failed",
        "cancelled",
        "expired",
    }
    assert schemas["Quote"]["properties"]["usdcAmount"]["type"] == "string"
    assert {"injectedText", "invoiceHash", "nameDiff", "xdrChecks", "statusSources"} <= {
        field for schema in schemas.values() for field in schema.get("properties", {})
    }


@pytest.mark.parametrize(("path", "method"), EXPECTED_PATHS.items())
def test_contract_routes_are_unimplemented(path, method):
    response = asyncio.run(
        _request(method, path.format(id="unit-test"), headers={"X-Idempotency-Key": "unit-test"})
    )

    assert response.status_code == 501


def test_start_payout_requires_idempotency_header():
    response = asyncio.run(_request("POST", "/api/batches/unit-test/payout"))
    assert response.status_code == 422


def test_contract_routes_are_absent_from_the_runtime_app():
    assert not EXPECTED_PATHS.keys() & create_app().openapi()["paths"].keys()
