"""Pure VoP decision and name-diff generation."""

from collections.abc import Iterable
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from difflib import SequenceMatcher
from enum import StrEnum
from typing import Literal

from rapidfuzz.fuzz import token_set_ratio

from .normalization import normalize_name


@dataclass(frozen=True, slots=True)
class BankDetails:
    bank_bin: str
    account_number: str


@dataclass(frozen=True, slots=True)
class Supplier:
    name: str
    accounts: tuple[BankDetails, ...]


class VopOutcome(StrEnum):
    MATCH = "Match"
    CLOSE = "Close"
    NO_MATCH = "No match"
    NEW_PAYEE = "New payee"
    DETAILS_CHANGED = "Details changed"
    DUPLICATE_INVOICE = "Duplicate invoice"


_MATCH_THRESHOLD = 92
_CLOSE_THRESHOLD = 80

_APPROVALS = {
    VopOutcome.MATCH: 1,
    VopOutcome.CLOSE: 2,
    VopOutcome.NO_MATCH: 0,
    VopOutcome.NEW_PAYEE: 2,
    VopOutcome.DETAILS_CHANGED: 0,
    VopOutcome.DUPLICATE_INVOICE: 0,
}


@dataclass(frozen=True, slots=True)
class DiffSegment:
    kind: Literal["equal", "insert", "delete", "replace"]
    text: str


@dataclass(frozen=True, slots=True)
class NameDiff:
    """Ordered segments for each normalized name, including both sides of replacements."""

    invoice: tuple[DiffSegment, ...]
    bank: tuple[DiffSegment, ...]


@dataclass(frozen=True, slots=True)
class VopResult:
    invoice_name: str
    bank_name: str | None
    bank_details: BankDetails
    registered_accounts: tuple[BankDetails, ...]
    outcome: VopOutcome
    required_approvals: int
    blocked: bool
    similarity: float | None
    name_diff: NameDiff


def _diff_names(invoice: str, bank: str) -> NameDiff:
    invoice_segments = []
    bank_segments = []
    matcher = SequenceMatcher(a=invoice, b=bank, autojunk=False)
    for kind, invoice_start, invoice_end, bank_start, bank_end in matcher.get_opcodes():
        if invoice_start < invoice_end:
            invoice_segments.append(DiffSegment(kind, invoice[invoice_start:invoice_end]))
        if bank_start < bank_end:
            bank_segments.append(DiffSegment(kind, bank[bank_start:bank_end]))
    return NameDiff(tuple(invoice_segments), tuple(bank_segments))


def _assess(
    invoice: str,
    bank: str,
    bank_details: BankDetails,
    suppliers: Iterable[Supplier],
    invoice_hash: str,
    seen_invoice_hashes: AbstractSet[str],
) -> tuple[VopOutcome, float | None, tuple[BankDetails, ...]]:
    if invoice_hash in seen_invoice_hashes:
        return VopOutcome.DUPLICATE_INVOICE, None, ()

    if not invoice:
        return VopOutcome.NO_MATCH, None, ()
    registered = [supplier for supplier in suppliers if normalize_name(supplier.name) == invoice]
    if not registered:
        if not bank:
            return VopOutcome.NO_MATCH, None, ()
        similarity = token_set_ratio(invoice, bank)
        if similarity >= _CLOSE_THRESHOLD:
            return VopOutcome.NEW_PAYEE, similarity, ()
        return VopOutcome.NO_MATCH, similarity, ()

    registered_accounts = tuple(account for supplier in registered for account in supplier.accounts)
    if bank_details not in registered_accounts:
        return VopOutcome.DETAILS_CHANGED, None, registered_accounts

    # The normalized invoice name here is also the normalized registry name.
    similarity = token_set_ratio(invoice, bank)
    if similarity >= _MATCH_THRESHOLD:
        return VopOutcome.MATCH, similarity, registered_accounts
    if similarity >= _CLOSE_THRESHOLD:
        return VopOutcome.CLOSE, similarity, registered_accounts
    return VopOutcome.NO_MATCH, similarity, registered_accounts


def verify_payee(
    *,
    invoice_name: str,
    bank_name: str | None,
    bank_details: BankDetails,
    suppliers: Iterable[Supplier],
    invoice_hash: str,
    seen_invoice_hashes: AbstractSet[str],
) -> VopResult:
    """Check duplicates, then new payees, then changed details, then registered names.

    A supplier is looked up by exact normalized invoice name. A new payee must
    have two nonempty normalized names that meet the Close threshold.
    For a registered supplier, the bank BIN and account number must match a
    registered pair before name scoring.
    """
    invoice = normalize_name(invoice_name)
    bank = normalize_name(bank_name or "")
    outcome, similarity, registered_accounts = _assess(
        invoice, bank, bank_details, suppliers, invoice_hash, seen_invoice_hashes
    )
    approvals = _APPROVALS[outcome]

    return VopResult(
        invoice_name=invoice_name,
        bank_name=bank_name,
        bank_details=bank_details,
        registered_accounts=registered_accounts,
        outcome=outcome,
        required_approvals=approvals,
        blocked=approvals == 0,
        similarity=similarity,
        name_diff=_diff_names(invoice, bank),
    )
