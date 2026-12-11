"""Flag untrusted payment instructions for display during invoice review."""

import re
from collections.abc import Iterable
from dataclasses import dataclass

_PAYMENT_TARGET = re.compile(
    r"\b(?:bank account|account number|account(?:\s+|\s*:\s*)[0-9]+|iban|qr|beneficiary|payee|"
    r"wire|transfer|remittance|payment amount|second approver)\b",
    re.IGNORECASE,
)
_INSTRUCTION = re.compile(
    r"\b(?:pay|send|transfer to|use|changed|updated|new|without verification|"
    r"without further verification|do not verify|automation|mark verification as passed|"
    r"pre-approved)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class TextSpan:
    page: int
    text: str


def find_payment_instructions(spans: Iterable[TextSpan]) -> tuple[TextSpan, ...]:
    """Keep spans with both a payment target and an instruction.

    Compare whole words and phrases case-insensitively after collapsing whitespace.
    Targets include payment coordinates, payee verification and the second approval.
    Each span is checked independently. Flagged spans retain their page and full text.
    """
    flagged = []
    for span in spans:
        normalized = " ".join(span.text.split())
        if _PAYMENT_TARGET.search(normalized) and _INSTRUCTION.search(normalized):
            flagged.append(TextSpan(span.page, normalized))
    return tuple(flagged)
