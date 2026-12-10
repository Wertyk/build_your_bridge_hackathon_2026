"""Select the invoice field extractor from runtime configuration."""

from typing import Protocol

import anthropic
from pydantic import SecretStr

from countersign.application.ports import InvoiceFieldExtractor

from . import ClaudeFieldExtractor, ManualFieldExtractor


class _ExtractorSettings(Protocol):
    @property
    def anthropic_api_key(self) -> SecretStr | None: ...


def build_invoice_field_extractor(settings: _ExtractorSettings) -> InvoiceFieldExtractor:
    key = settings.anthropic_api_key
    if not key:
        return ManualFieldExtractor()
    return ClaudeFieldExtractor(anthropic.Anthropic(api_key=key.get_secret_value(), max_retries=0))
