import json
from pathlib import Path

from countersign.adapters.http.api_contract import create_contract_app

CONTRACT_PATH = Path(__file__).resolve().parents[2] / "openapi.json"
EXPECTED_PATHS = {
    "/api/meta": "get",
    "/api/suppliers": "get",
    "/api/operator": "get",
    "/api/invoices": "get",
    "/api/invoices/{id}": "get",
    "/api/batches": "get",
    "/api/batches/{id}": "get",
    "/api/batches/{id}/approve": "post",
    "/api/batches/{id}/payout": "post",
    "/api/payouts/{id}/decision": "post",
    "/api/payouts/{id}/reapprove": "post",
    "/api/payouts/{id}/cancel": "post",
    "/api/payouts/{id}": "get",
    "/api/payouts/{id}/events": "get",
    "/api/passports/{id}": "get",
    "/api/passports": "get",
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


def test_openapi_documents_the_frontend_routes():
    spec = create_contract_app().openapi()
    paths = spec["paths"]
    assert {path: list(methods) for path, methods in paths.items()} == {
        path: ["get", "post"] if path in {"/api/invoices", "/api/batches"} else [method]
        for path, method in EXPECTED_PATHS.items()
    }

    def content(path):
        return paths[path][EXPECTED_PATHS[path]]["responses"]["200"]["content"]

    assert content("/api/invoices")["application/json"]["schema"]["items"] == {
        "$ref": "#/components/schemas/Invoice"
    }
    assert content("/api/passports")["application/json"]["schema"]["items"] == {
        "$ref": "#/components/schemas/PassportSummary"
    }
    assert paths["/api/operator"]["get"]["security"] == [{"HTTPBearer": []}]
    for path, model in (
        ("/api/meta", "ApiMeta"),
        ("/api/operator", "OperatorIdentity"),
        ("/api/invoices/{id}", "Invoice"),
        ("/api/batches/{id}", "Batch"),
        ("/api/batches/{id}/approve", "Batch"),
        ("/api/batches/{id}/payout", "PayoutStarted"),
        ("/api/payouts/{id}/decision", "PayoutDecision"),
        ("/api/payouts/{id}/reapprove", "PayoutDecision"),
        ("/api/payouts/{id}/cancel", "PayoutDecision"),
        ("/api/payouts/{id}", "PayoutSummary"),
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
    assert "`end`" in paths["/api/payouts/{id}/events"]["get"]["responses"]["200"]["description"]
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


def test_openapi_documents_public_batch_listing():
    operation = create_contract_app().openapi()["paths"]["/api/batches"]["get"]
    schema = operation["responses"]["200"]["content"]["application/json"]["schema"]
    assert schema["type"] == "array"
    assert schema["items"] == {"$ref": "#/components/schemas/Batch"}
    assert "security" not in operation


def test_openapi_documents_batch_creation():
    spec = create_contract_app().openapi()
    operation = spec["paths"]["/api/batches"]["post"]
    assert operation["requestBody"]["required"] is True
    assert operation["requestBody"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/BatchCreate"
    }
    batch_create = spec["components"]["schemas"]["BatchCreate"]
    assert batch_create["required"] == ["invoiceIds"]
    invoice_ids = batch_create["properties"]["invoiceIds"]
    assert invoice_ids["type"] == "array"
    assert invoice_ids["items"] == {"type": "string"}
    assert invoice_ids["minItems"] == 1
    assert invoice_ids["uniqueItems"] is True

    responses = operation["responses"]
    assert responses["201"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/Batch"
    }
    assert "unknown" in responses["404"]["description"].lower()
    assert "blocked" in responses["409"]["description"].lower()


def test_openapi_documents_batch_status_and_nullable_payout_id():
    schemas = create_contract_app().openapi()["components"]["schemas"]
    assert set(schemas["BatchStatus"]["enum"]) == {
        "awaiting_approval",
        "approved",
        "paying",
        "paid",
        "partially_paid",
        "needs_decision",
        "failed",
        "cancelled",
    }
    batch = schemas["Batch"]
    assert batch["properties"]["status"] == {"$ref": "#/components/schemas/BatchStatus"}
    assert "payoutId" in batch["required"]
    assert batch["properties"]["payoutId"]["anyOf"] == [{"type": "string"}, {"type": "null"}]
    assert "rows" in batch["required"]
    assert batch["properties"]["rows"]["items"] == {"$ref": "#/components/schemas/BatchRow"}
    assert schemas["BatchRow"]["required"] == ["invoiceId", "payoutId", "state", "outcome"]


def test_openapi_documents_multipart_upload_and_write_authentication():
    paths = create_contract_app().openapi()["paths"]
    upload = paths["/api/invoices"]["post"]
    schema = upload["requestBody"]["content"]["multipart/form-data"]["schema"]
    assert schema["required"] == ["file"]
    assert schema["properties"] == {
        "file": {"type": "string", "format": "binary"},
        "supplierName": {"type": "string"},
        "invoiceNumber": {"type": "string"},
    }
    assert upload["responses"]["201"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/Invoice"
    }
    for path in ("/invoices", "/batches", "/batches/{id}/approve", "/batches/{id}/payout"):
        operation = paths["/api" + path]["post"]
        assert operation["security"] == [{"HTTPBearer": []}]
        assert "WWW-Authenticate" in operation["responses"]["401"]["headers"]
        assert operation["responses"]["403"]["content"]["application/json"]["schema"] == {
            "$ref": "#/components/schemas/ErrorResponse"
        }


def test_supplier_contract_contains_names_only():
    spec = create_contract_app().openapi()
    operation = spec["paths"]["/api/suppliers"]["get"]
    assert "security" not in operation
    assert operation["responses"]["200"]["content"]["application/json"]["schema"]["items"] == {
        "$ref": "#/components/schemas/SupplierName"
    }
    assert set(spec["components"]["schemas"]["SupplierName"]["properties"]) == {"name"}
