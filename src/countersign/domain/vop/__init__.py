"""Verification of Payee and approval policy."""

from .engine import (
    BankDetails,
    DiffSegment,
    NameDiff,
    Supplier,
    VopOutcome,
    VopResult,
    verify_payee,
)
from .normalization import normalize_name

__all__ = [
    "BankDetails",
    "DiffSegment",
    "NameDiff",
    "Supplier",
    "VopOutcome",
    "VopResult",
    "normalize_name",
    "verify_payee",
]
