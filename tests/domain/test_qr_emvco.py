from binascii import crc_hqx
from decimal import Decimal
from pathlib import Path

import pytest

from countersign.domain.qr import (
    QrError,
    QrFormatError,
    generate_vietqr,
    make_poisoned_vietqr,
    parse_qr,
)

SANDBOX_FIXTURE = Path(__file__).parents[1] / "fixtures" / "qr" / "gaian-sandbox-vietqr.txt"
SANDBOX_QR = SANDBOX_FIXTURE.read_text(encoding="ascii").removesuffix("\n")


def _with_crc(body: str) -> str:
    prefix = body + "6304"
    return prefix + f"{crc_hqx(prefix.encode('utf-8'), 0xFFFF):04X}"


def test_gaian_sandbox_vietqr() -> None:
    qr = parse_qr(SANDBOX_QR)

    assert qr.format == "vietqr"
    assert qr.country == "VN"
    assert (qr.currency_numeric, qr.currency_alpha) == ("704", "VND")
    assert (qr.bank_bin, qr.account_number, qr.service) == (
        "970407",
        "9704000000000018",
        "QRIBFTTA",
    )
    assert qr.amount is None
    assert qr.merchant_name is None
    assert qr.raw == SANDBOX_QR
    assert qr.tags["63"] == "7A5B"


def test_generic_emvco_preserves_unknown_tags_and_php_currency() -> None:
    raw = _with_crc("00020138160012example.test53036085406500.505802PH5909ACME DEMO6504Demo")
    qr = parse_qr(raw)

    assert qr.format == "emvco"
    assert qr.country == "PH"
    assert (qr.currency_numeric, qr.currency_alpha) == ("608", "PHP")
    assert (qr.bank_bin, qr.account_number, qr.service) == (None, None, None)
    assert qr.amount == Decimal("500.50")
    assert qr.merchant_name == "ACME DEMO"
    assert qr.tags["38"] == "0012example.test"
    assert qr.tags["65"] == "Demo"


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        (SANDBOX_QR[:-1] + "0", "CRC mismatch"),
        (SANDBOX_QR + "6501X", "CRC must be the final"),
        (SANDBOX_QR[:-8], "CRC must be the final"),
        (SANDBOX_QR[:-4] + "ZZZZ", "four uppercase hexadecimal"),
        (_with_crc("0002015399704"), "Truncated value for tag 53"),
        (_with_crc("00020153005802VN"), "Zero-length value for tag 53"),
        (_with_crc("000201５３０３704"), "Invalid TLV header"),
        (_with_crc("0002015802VN"), "Currency"),
        (_with_crc("0002015303704"), "Country"),
        (_with_crc(SANDBOX_QR[:-8] + "5303608"), "Duplicate tag 53"),
        (_with_crc(SANDBOX_QR[:-8].replace("011697", "019997")), "Truncated value for tag 01"),
        (_with_crc(SANDBOX_QR[:-8] + "62050899X"), "Truncated value for tag 08"),
        (b"\xff", "UTF-8"),
        ("00020153037045802VN5901\ud8006304FFFF", "UTF-8"),
    ],
)
def test_invalid_qr_is_rejected(raw: str | bytes, message: str) -> None:
    with pytest.raises(QrFormatError, match=message):
        parse_qr(raw)


@pytest.mark.parametrize("amount", ["0", "-1", "3e2", "NaN", "1.2.3", "12345678901234"])
def test_invalid_amount_is_rejected_with_valid_crc(amount: str) -> None:
    raw = _with_crc(SANDBOX_QR[:-8] + f"54{len(amount):02d}{amount}")
    with pytest.raises(QrFormatError, match="Amount"):
        parse_qr(raw)


@pytest.mark.parametrize("service", ["QRIBFTTA", "QRIBFTTC"])
def test_vietqr_round_trip(service: str) -> None:
    raw = generate_vietqr(
        bank_bin="000001",
        account_number="000000000123",
        service=service,
        amount=Decimal("1250.50"),
        currency_numeric="704",
        country="VN",
        merchant_name="DEMO SUPPLIER",
        purpose="Hóa đơn 42",
    )
    qr = parse_qr(raw.encode("utf-8"))

    assert qr.format == "vietqr"
    assert qr.bank_bin == "000001"
    assert qr.account_number == "000000000123"
    assert qr.service == service
    assert qr.amount == Decimal("1250.50")
    assert (qr.currency_numeric, qr.currency_alpha) == ("704", "VND")
    assert qr.country == "VN"
    assert qr.merchant_name == "DEMO SUPPLIER"
    assert qr.purpose == "Hóa đơn 42"
    assert qr.raw == raw
    assert qr.tags["62"] == "0810Hóa đơn 42"
    assert qr.tags["01"] == "12"
    assert raw == _with_crc(raw[:-8])


def test_generate_vietqr_with_optional_fields_omitted() -> None:
    qr = parse_qr(generate_vietqr(bank_bin="000001", account_number="000000000123"))

    assert qr.tags["01"] == "11"
    assert (qr.amount, qr.merchant_name, qr.purpose) == (None, None, None)
    assert qr.service == "QRIBFTTA"


@pytest.mark.parametrize("amount", [Decimal("NaN"), Decimal("Infinity"), Decimal("1e1000000")])
def test_generate_vietqr_rejects_amounts_outside_wire_format(amount: Decimal) -> None:
    with pytest.raises(QrError, match="Amount"):
        generate_vietqr(bank_bin="000001", account_number="000000000123", amount=amount)


@pytest.mark.parametrize(
    ("bank_bin", "account_number"),
    [("000002", None), (None, "0000000000124"), ("000002", "000000000124")],
)
def test_poisoned_vietqr_changes_only_destination(
    bank_bin: str | None, account_number: str | None
) -> None:
    generated = generate_vietqr(
        bank_bin="000001",
        account_number="000000000123",
        amount=Decimal("1870.50"),
        merchant_name="DEMO SUPPLIER",
        purpose="Invoice 42",
    )
    original = parse_qr(_with_crc(generated[:-8] + "6504Demo"))
    poisoned = parse_qr(
        make_poisoned_vietqr(original.raw, bank_bin=bank_bin, account_number=account_number)
    )

    assert poisoned.bank_bin == (bank_bin or original.bank_bin)
    assert poisoned.account_number == (account_number or original.account_number)
    assert (poisoned.bank_bin, poisoned.account_number) != (
        original.bank_bin,
        original.account_number,
    )
    assert poisoned.merchant_name == original.merchant_name
    assert poisoned.amount == original.amount
    assert poisoned.purpose == original.purpose
    assert poisoned.service == original.service
    assert {k: v for k, v in poisoned.tags.items() if k not in {"38", "63"}} == {
        k: v for k, v in original.tags.items() if k not in {"38", "63"}
    }


def test_poisoned_vietqr_preserves_unknown_nested_tags() -> None:
    recipient = "0006000001010401239901X"
    napas = f"0010A00000072701{len(recipient):02d}{recipient}0208QRIBFTTA9901Y"
    original = _with_crc(f"00020138{len(napas):02d}{napas}53037045802VN")

    variant = parse_qr(make_poisoned_vietqr(original, account_number="00456"))

    assert variant.account_number == "00456"
    assert variant.tags["38"] == "0010A000000727012400060000010105004569901X0208QRIBFTTA9901Y"


def test_poisoned_vietqr_rejects_unchanged_destination() -> None:
    with pytest.raises(QrError, match="must change"):
        make_poisoned_vietqr(SANDBOX_QR, bank_bin="970407")
