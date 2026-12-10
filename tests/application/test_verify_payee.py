from binascii import crc_hqx
from hashlib import sha256
from unittest.mock import Mock

import pytest

from countersign.application.ports import PayeeLookup, SupplierRegistry
from countersign.application.verify_payee import VerifyPayee
from countersign.domain.qr import QrError, generate_vietqr
from countersign.domain.vop import BankDetails, Supplier, VopOutcome

DETAILS = BankDetails("970407", "00123456")
QR = generate_vietqr(bank_bin=DETAILS.bank_bin, account_number=DETAILS.account_number)
SUPPLIER = Supplier("Maviren Portafeli", (DETAILS,))


@pytest.fixture
def ports():
    lookup = Mock(spec=PayeeLookup)
    lookup.parse_qr.return_value = (SUPPLIER.name.upper(), DETAILS)
    registry = Mock(spec=SupplierRegistry)
    registry.list_suppliers.return_value = (SUPPLIER,)
    return lookup, registry


def test_uses_bank_beneficiary_and_registry(ports):
    lookup, registry = ports
    parsed, result = VerifyPayee(lookup, registry)(QR, SUPPLIER.name)

    assert parsed.raw == QR
    assert result.outcome == VopOutcome.MATCH
    assert result.bank_name == SUPPLIER.name.upper()
    assert result.bank_details == DETAILS
    lookup.parse_qr.assert_called_once_with(QR)
    registry.list_suppliers.assert_called_once_with()


def test_invalid_qr_is_rejected_before_provider_lookup(ports):
    lookup, registry = ports
    with pytest.raises(QrError):
        VerifyPayee(lookup, registry)("invalid payload", SUPPLIER.name)
    lookup.parse_qr.assert_not_called()
    registry.list_suppliers.assert_not_called()


def test_bank_details_must_match_the_qr(ports):
    lookup, registry = ports
    lookup.parse_qr.return_value = (SUPPLIER.name, BankDetails("970407", "00000000"))

    with pytest.raises(ValueError, match="recipient differs"):
        VerifyPayee(lookup, registry)(QR, SUPPLIER.name)
    registry.list_suppliers.assert_not_called()


def test_vietqr_account_template_cannot_use_another_country(ports):
    lookup, registry = ports
    prefix = QR[:-4].replace("5802VN", "5802TH")
    qr = prefix + f"{crc_hqx(prefix.encode(), 0xFFFF):04X}"

    with pytest.raises(ValueError, match="Vietnamese VietQR"):
        VerifyPayee(lookup, registry)(qr, SUPPLIER.name)
    lookup.parse_qr.assert_not_called()


def test_duplicate_uses_caller_supplied_hashes(ports):
    _, result = VerifyPayee(*ports)(
        QR, SUPPLIER.name, seen_invoice_hashes={sha256(QR.encode()).hexdigest()}
    )
    assert result.outcome == VopOutcome.DUPLICATE_INVOICE
    assert result.blocked
