"""Descriptive invoice fields with their provenance."""

from dataclasses import dataclass
from decimal import Decimal
from typing import Literal


@dataclass(frozen=True, slots=True)
class FieldValue:
    value: str
    source: Literal["llm", "manual"]
    confidence: Decimal | None = None


@dataclass(frozen=True, slots=True)
class ExtractedFields:
    invoice_number: FieldValue | None = None
    supplier_name: FieldValue | None = None
    purpose: FieldValue | None = None
    due_date: FieldValue | None = None
