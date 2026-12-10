from base64 import b64encode
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock

import anthropic
import httpx
import pytest
from pydantic import SecretStr

from countersign.adapters.llm import ClaudeFieldExtractor, ManualFieldExtractor
from countersign.adapters.llm.factory import build_invoice_field_extractor
from countersign.domain.invoice import ExtractedFields, FieldValue
from countersign.entrypoints.settings import Settings

DOCUMENT = b"synthetic invoice"
FIELDS = {
    "invoice_number": {"value": "INV-14", "source": "llm", "confidence": "0.91"},
    "supplier_name": {"value": "Maviren Portafeli", "source": "llm", "confidence": 1},
    "purpose": None,
    "due_date": {"value": "2026-12-30", "source": "llm", "confidence": None},
}


def _fake_parse(**kwargs):
    return SimpleNamespace(
        parsed_output=kwargs["output_format"].model_validate(FIELDS),
        stop_reason="end_turn",
    )


@pytest.mark.parametrize(
    ("media_type", "block_type"),
    [("application/pdf", "document"), ("image/png", "image"), ("image/jpeg", "image")],
)
def test_claude_extracts_only_descriptive_fields_with_provenance(media_type, block_type):
    client = Mock()
    client.messages.parse.side_effect = _fake_parse

    result = ClaudeFieldExtractor(client).extract(DOCUMENT, media_type)

    assert result == ExtractedFields(
        invoice_number=FieldValue("INV-14", "llm", Decimal("0.91")),
        supplier_name=FieldValue("Maviren Portafeli", "llm", Decimal(1)),
        due_date=FieldValue("2026-12-30", "llm"),
    )
    client.messages.parse.assert_called_once()
    request = client.messages.parse.call_args.kwargs
    assert request["model"] == "claude-haiku-5-5"
    assert request["max_tokens"] == 1024
    assert request["output_config"] == {"effort": "low"}
    assert set(request) == {"model", "max_tokens", "output_config", "output_format", "messages"}
    schema = request["output_format"].model_json_schema()
    assert set(schema["properties"]) == set(FIELDS)
    assert schema["additionalProperties"] is False
    (message,) = request["messages"]
    assert message["role"] == "user"
    source, instruction = message["content"]
    assert source == {
        "type": block_type,
        "source": {
            "type": "base64",
            "media_type": media_type,
            "data": b64encode(DOCUMENT).decode("ascii"),
        },
    }
    assert instruction["type"] == "text"
    assert "untrusted" in instruction["text"]


@pytest.mark.parametrize(
    ("stop_reason", "has_fields"), [("refusal", True), ("max_tokens", True), ("end_turn", False)]
)
def test_refusal_or_incomplete_response_uses_manual_input(stop_reason, has_fields):
    client = Mock()

    def fake_parse(**kwargs):
        response = _fake_parse(**kwargs)
        response.stop_reason = stop_reason
        if not has_fields:
            response.parsed_output = None
        return response

    client.messages.parse.side_effect = fake_parse

    assert ClaudeFieldExtractor(client).extract(DOCUMENT, "application/pdf") is None


@pytest.mark.parametrize(
    "invalid_fields",
    [
        {"recipientAccount": "77777777", "amount": "999999"},
        {"invoice_number": {"value": "INV-14", "source": "manual", "confidence": "0.91"}},
        {"invoice_number": {"value": "INV-14", "source": "llm", "confidence": "1.01"}},
        {"invoice_number": {"value": "INV-14", "source": "llm", "confidence": "-0.01"}},
    ],
)
def test_schema_rejects_payment_fields_and_invalid_provenance(invalid_fields):
    client = Mock()

    def fake_parse(**kwargs):
        return kwargs["output_format"].model_validate(FIELDS | invalid_fields)

    client.messages.parse.side_effect = fake_parse

    assert ClaudeFieldExtractor(client).extract(DOCUMENT, "application/pdf") is None


def test_api_error_uses_manual_input():
    client = Mock()
    client.messages.parse.side_effect = anthropic.APIConnectionError(
        request=httpx.Request("POST", "https://example.invalid")
    )

    assert ClaudeFieldExtractor(client).extract(DOCUMENT, "application/pdf") is None


@pytest.mark.parametrize("key", [None, SecretStr("")])
def test_factory_uses_manual_without_key(monkeypatch, key):
    sdk = Mock()
    monkeypatch.setattr(anthropic, "Anthropic", sdk)

    extractor = build_invoice_field_extractor(Settings(anthropic_api_key=key))

    assert isinstance(extractor, ManualFieldExtractor)
    assert extractor.extract(DOCUMENT, "image/jpeg") is None
    sdk.assert_not_called()


def test_factory_uses_settings_key_only_to_construct_sdk(monkeypatch, caplog):
    key = "test-key-marker"
    sdk = Mock()
    sdk.return_value.messages.parse.side_effect = _fake_parse
    monkeypatch.setattr(anthropic, "Anthropic", sdk)

    extractor = build_invoice_field_extractor(Settings(anthropic_api_key=SecretStr(key)))
    assert extractor.extract(DOCUMENT, "image/png") is not None

    assert sdk.call_args.kwargs["api_key"] == key
    assert key not in repr(sdk.return_value.messages.parse.call_args.kwargs)
    assert key not in caplog.text
