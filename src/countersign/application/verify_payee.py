"""Check a QR beneficiary against the supplier registry."""

from collections.abc import Sequence
from collections.abc import Set as AbstractSet
from hashlib import sha256

from countersign.application.ports import PayeeLookup, SupplierRegistry
from countersign.domain.qr import ParsedQr, parse_qr
from countersign.domain.vop import BankDetails, VopResult, verify_payee
from countersign.domain.vop.engine import SeenInvoice, payment_keys


class VerifyPayee:
    def __init__(self, lookup: PayeeLookup, registry: SupplierRegistry) -> None:
        self._lookup = lookup
        self._registry = registry

    def __call__(
        self,
        qr: str,
        supplier_name: str,
        *,
        seen_invoice_hashes: AbstractSet[str] = frozenset(),
        seen_invoices: Sequence[SeenInvoice] = (),
    ) -> tuple[ParsedQr, VopResult]:
        parsed = parse_qr(qr)
        if (parsed.country, parsed.currency_alpha) != ("VN", "VND"):
            raise ValueError("A Vietnamese VietQR in VND is required")
        if parsed.bank_bin is None or parsed.account_number is None:
            raise ValueError("A VietQR with bank and account details is required")
        bank_name, bank_details = self._lookup.parse_qr(parsed.raw)
        if bank_details != BankDetails(parsed.bank_bin, parsed.account_number):
            raise ValueError("The provider recipient differs from the QR")

        result = verify_payee(
            invoice_name=supplier_name,
            bank_name=bank_name,
            bank_details=bank_details,
            suppliers=self._registry.list_suppliers(),
            invoice_hash=sha256(parsed.raw.encode()).hexdigest(),
            seen_invoice_hashes=seen_invoice_hashes,
            keys=payment_keys(parsed),
            seen_invoices=seen_invoices,
        )
        return parsed, result
