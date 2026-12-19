"""Pure VoP decision and name-diff generation."""

from collections.abc import Iterable, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass, replace
from difflib import SequenceMatcher
from enum import StrEnum
from hashlib import sha256
from json import dumps
from typing import Literal

from rapidfuzz.fuzz import token_set_ratio

from countersign.domain.qr import ParsedQr

from .normalization import normalize_name


@dataclass(frozen=True, slots=True)
class BankDetails:
    bank_bin: str
    account_number: str


@dataclass(frozen=True, slots=True)
class Supplier:
    name: str
    accounts: tuple[BankDetails, ...]


@dataclass(frozen=True, slots=True)
class PaymentKeys:
    payment_identity: str
    payee_amount_identity: str


def payment_keys(qr: ParsedQr) -> PaymentKeys | None:
    """Hash the payment coordinates when the QR specifies a recipient and amount."""
    if qr.bank_bin is None or qr.account_number is None or qr.amount is None:
        return None

    amount = format(qr.amount, "f")
    if "." in amount:
        amount = amount.rstrip("0").rstrip(".")
    payee_amount = (qr.bank_bin, qr.account_number, amount, qr.currency_numeric)
    purpose = " ".join((qr.purpose or "").upper().split())
    return PaymentKeys(
        payment_identity=sha256(dumps((*payee_amount, purpose)).encode()).hexdigest(),
        payee_amount_identity=sha256(dumps(payee_amount).encode()).hexdigest(),
    )


@dataclass(frozen=True, slots=True)
class SeenInvoice:
    invoice_id: str
    invoice_hash: str
    payment_keys: PaymentKeys | None


class VopOutcome(StrEnum):
    MATCH = "Match"
    CLOSE = "Close"
    NO_MATCH = "No match"
    NEW_PAYEE = "New payee"
    DETAILS_CHANGED = "Details changed"
    DUPLICATE_INVOICE = "Duplicate invoice"
    POSSIBLE_DUPLICATE = "Possible duplicate"


_MATCH_THRESHOLD = 92
_CLOSE_THRESHOLD = 80

_APPROVALS = {
    VopOutcome.MATCH: 1,
    VopOutcome.CLOSE: 2,
    VopOutcome.NO_MATCH: 0,
    VopOutcome.NEW_PAYEE: 2,
    VopOutcome.DETAILS_CHANGED: 0,
    VopOutcome.DUPLICATE_INVOICE: 0,
    VopOutcome.POSSIBLE_DUPLICATE: 2,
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
class DuplicateWarning:
    invoice_id: str
    reason: str = "Same bank account and amount as an earlier invoice."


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
    duplicate_warning: DuplicateWarning | None = None
    bank_name_supplier: str | None = None
    bank_name_supplier_account_on_file: bool | None = None


def find_duplicate(
    *,
    invoice_hash: str,
    keys: PaymentKeys | None,
    seen_invoices: Sequence[SeenInvoice],
) -> tuple[VopOutcome | None, DuplicateWarning | None]:
    """Find a duplicate in payment history, giving exact matches precedence."""
    possible_duplicate = None
    for previous in seen_invoices:
        if invoice_hash == previous.invoice_hash:
            return VopOutcome.DUPLICATE_INVOICE, None
        if keys is None or previous.payment_keys is None:
            continue
        if keys.payment_identity == previous.payment_keys.payment_identity:
            return VopOutcome.DUPLICATE_INVOICE, None
        if (
            possible_duplicate is None
            and keys.payee_amount_identity == previous.payment_keys.payee_amount_identity
        ):
            possible_duplicate = previous.invoice_id

    if possible_duplicate is not None:
        return VopOutcome.POSSIBLE_DUPLICATE, DuplicateWarning(possible_duplicate)
    return None, None


def check_invoice_duplicates(
    result: VopResult,
    *,
    invoice_hash: str,
    keys: PaymentKeys | None,
    seen_invoices: Sequence[SeenInvoice],
) -> VopResult:
    """Recheck a VoP decision against the invoices visible at write time."""
    duplicate, warning = find_duplicate(
        invoice_hash=invoice_hash, keys=keys, seen_invoices=seen_invoices
    )
    if duplicate == VopOutcome.DUPLICATE_INVOICE:
        return replace(
            result,
            outcome=duplicate,
            required_approvals=_APPROVALS[duplicate],
            blocked=True,
            similarity=None,
            registered_accounts=(),
            duplicate_warning=None,
        )
    if duplicate == VopOutcome.POSSIBLE_DUPLICATE and not result.blocked:
        return replace(
            result,
            outcome=duplicate,
            required_approvals=_APPROVALS[duplicate],
            duplicate_warning=warning,
        )
    return result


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
) -> tuple[VopOutcome, float | None, tuple[BankDetails, ...]]:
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
    seen_invoice_hashes: AbstractSet[str] = frozenset(),
    keys: PaymentKeys | None = None,
    seen_invoices: Sequence[SeenInvoice] = (),
) -> VopResult:
    """Verify bank details and names, with full duplicates taking precedence.

    A supplier is looked up by exact normalized invoice name. A new payee must
    have two nonempty normalized names that meet the Close threshold.
    For a registered supplier, the bank BIN and account number must match a
    registered pair before name scoring.
    """
    invoice = normalize_name(invoice_name)
    bank = normalize_name(bank_name or "")
    suppliers = tuple(suppliers)
    if invoice_hash in seen_invoice_hashes:
        duplicate, warning = VopOutcome.DUPLICATE_INVOICE, None
    else:
        duplicate, warning = find_duplicate(
            invoice_hash=invoice_hash, keys=keys, seen_invoices=seen_invoices
        )
    if duplicate == VopOutcome.DUPLICATE_INVOICE:
        outcome, similarity, registered_accounts = duplicate, None, ()
    else:
        outcome, similarity, registered_accounts = _assess(invoice, bank, bank_details, suppliers)
        if duplicate == VopOutcome.POSSIBLE_DUPLICATE and _APPROVALS[outcome] > 0:
            outcome = duplicate
    approvals = _APPROVALS[outcome]
    bank_suppliers = [
        supplier for supplier in suppliers if bank and normalize_name(supplier.name) == bank
    ]
    bank_account_on_file = (
        any(bank_details in supplier.accounts for supplier in bank_suppliers)
        if bank_suppliers
        else None
    )
    bank_name_supplier = (
        bank_suppliers[0].name
        if bank_suppliers and (outcome != VopOutcome.MATCH or bank != invoice)
        else None
    )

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
        duplicate_warning=warning if outcome == VopOutcome.POSSIBLE_DUPLICATE else None,
        bank_name_supplier=bank_name_supplier,
        bank_name_supplier_account_on_file=bank_account_on_file,
    )
