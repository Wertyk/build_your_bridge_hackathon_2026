"""EMVCo merchant-presented TLV with VietQR/NAPAS account fields."""

import re
from binascii import crc_hqx
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

_VIETQR_GUID = "A000000727"
_VIETQR_SERVICES = {"QRIBFTTA", "QRIBFTTC"}
_CURRENCIES = {"608": "PHP", "704": "VND"}
_MAX_AMOUNT_LENGTH = 13


class QrError(ValueError):
    """Malformed payment QR or invalid fields for VietQR generation."""


class QrFormatError(QrError):
    """The payload does not conform to the EMVCo or VietQR format."""


@dataclass(frozen=True)
class ParsedQr:
    """Payment fields and the original top-level TLV values, including unknown tags."""

    format: Literal["vietqr", "emvco"]
    country: str
    currency_numeric: str
    currency_alpha: str | None
    bank_bin: str | None
    account_number: str | None
    service: str | None
    amount: Decimal | None
    merchant_name: str | None
    purpose: str | None
    raw: str
    tags: dict[str, str]


def _read_tlv(payload: str, template: str) -> dict[str, str]:
    tags: dict[str, str] = {}
    offset = 0
    while offset < len(payload):
        header = payload[offset : offset + 4]
        if not re.fullmatch(r"[0-9]{4}", header):
            raise QrFormatError(f"Invalid TLV header at offset {offset} in {template}")
        tag = header[:2]
        length = int(header[2:])
        if length == 0:
            raise QrFormatError(f"Zero-length value for tag {tag} in {template}")
        end = offset + 4 + length
        if end > len(payload):
            raise QrFormatError(f"Truncated value for tag {tag} in {template}")
        if tag in tags:
            raise QrFormatError(f"Duplicate tag {tag} in {template}")
        tags[tag] = payload[offset + 4 : end]
        offset = end
    return tags


def _write_tlv(tags: dict[str, str]) -> str:
    parts = []
    for tag, value in tags.items():
        length = len(value)
        if not 1 <= length <= 99:
            raise QrError(f"Value for tag {tag} must contain 1 to 99 characters")
        parts.append(f"{tag}{length:02d}{value}")
    return "".join(parts)


def _checksum(prefix: str) -> str:
    # TLV lengths count characters. The CRC covers the UTF-8 bytes through '6304'.
    try:
        encoded = prefix.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise QrFormatError("QR payload must be valid UTF-8") from exc
    return f"{crc_hqx(encoded, 0xFFFF):04X}"


def _write_qr(tags: dict[str, str]) -> str:
    prefix = _write_tlv(tags) + "6304"
    return prefix + _checksum(prefix)


def _parse_amount(value: str) -> Decimal:
    if len(value) > _MAX_AMOUNT_LENGTH or not re.fullmatch(r"[0-9]+(?:\.[0-9]*)?", value):
        raise QrFormatError("Amount (tag 54) must be a decimal of up to 13 characters")
    amount = Decimal(value)
    if amount <= 0:
        raise QrFormatError("Amount (tag 54) must be positive")
    return amount


def _validate_destination(bank_bin: str, account_number: str) -> None:
    if not re.fullmatch(r"[0-9]{6}", bank_bin):
        raise QrFormatError("VietQR bank BIN (tag 38.01.00) must contain six digits")
    if not re.fullmatch(r"[!-~]+", account_number):
        raise QrFormatError("VietQR account (tag 38.01.01) must be a nonempty ASCII identifier")


def parse_qr(payload: str | bytes) -> ParsedQr:
    """Read fields from an EMVCo payload and validate its CRC-16/CCITT-FALSE."""
    try:
        raw = payload.decode("utf-8") if isinstance(payload, bytes) else payload
    except UnicodeDecodeError as exc:
        raise QrFormatError("QR payload must be valid UTF-8") from exc
    tags = _read_tlv(raw, "root")
    if next(reversed(tags), None) != "63":
        raise QrFormatError("CRC must be the final tag (63)")
    crc = tags["63"]
    if not re.fullmatch(r"[0-9A-F]{4}", crc):
        raise QrFormatError("CRC (tag 63) must contain four uppercase hexadecimal digits")
    if _checksum(raw[:-4]) != crc:
        raise QrFormatError("CRC mismatch (tag 63)")

    if not raw.startswith("000201"):
        raise QrFormatError("Payload format indicator (tag 00) must be 01 and come first")
    if "01" in tags and tags["01"] not in {"11", "12"}:
        raise QrFormatError("Point of initiation method (tag 01) must be 11 or 12")
    currency = tags.get("53", "")
    if not re.fullmatch(r"[0-9]{3}", currency):
        raise QrFormatError("Currency (tag 53) must contain a three-digit ISO 4217 code")
    country = tags.get("58", "")
    if not re.fullmatch(r"[A-Z]{2}", country):
        raise QrFormatError("Country (tag 58) must contain a two-letter uppercase code")
    amount = _parse_amount(tags["54"]) if "54" in tags else None
    merchant_name = tags.get("59")
    if merchant_name is not None and len(merchant_name) > 25:
        raise QrFormatError("Merchant name (tag 59) must contain at most 25 characters")
    additional_data = _read_tlv(tags["62"], "62") if "62" in tags else {}

    merchant_account = _read_tlv(tags["38"], "38") if "38" in tags else {}
    is_vietqr = merchant_account.get("00") == _VIETQR_GUID
    bank_bin = account_number = service = None
    if is_vietqr:
        recipient = _read_tlv(merchant_account.get("01", ""), "38.01")
        bank_bin = recipient.get("00", "")
        account_number = recipient.get("01", "")
        service = merchant_account.get("02")
        _validate_destination(bank_bin, account_number)
        if service not in _VIETQR_SERVICES:
            raise QrFormatError("VietQR service (tag 38.02) must be QRIBFTTA or QRIBFTTC")

    return ParsedQr(
        format="vietqr" if is_vietqr else "emvco",
        country=country,
        currency_numeric=currency,
        currency_alpha=_CURRENCIES.get(currency),
        bank_bin=bank_bin,
        account_number=account_number,
        service=service,
        amount=amount,
        merchant_name=merchant_name,
        purpose=additional_data.get("08"),
        raw=raw,
        tags=tags,
    )


def generate_vietqr(
    *,
    bank_bin: str,
    account_number: str,
    service: str = "QRIBFTTA",
    amount: Decimal | None = None,
    currency_numeric: str = "704",
    country: str = "VN",
    merchant_name: str | None = None,
    purpose: str | None = None,
) -> str:
    """Build a VietQR payload with optional amount, merchant name and purpose."""
    recipient = _write_tlv({"00": bank_bin, "01": account_number})
    tags = {
        "00": "01",
        "01": "11" if amount is None else "12",
        "38": _write_tlv({"00": _VIETQR_GUID, "01": recipient, "02": service}),
        "53": currency_numeric,
    }
    if amount is not None:
        # Bound the fixed-point conversion before it can expand a large exponent.
        if (
            not amount.is_finite()
            or amount.adjusted() >= _MAX_AMOUNT_LENGTH
            or amount.as_tuple().exponent < 2 - _MAX_AMOUNT_LENGTH
        ):
            raise QrError("Amount (tag 54) must be a decimal of up to 13 characters")
        tags["54"] = format(amount, "f")
    tags["58"] = country
    if merchant_name is not None:
        tags["59"] = merchant_name
    if purpose is not None:
        tags["62"] = _write_tlv({"08": purpose})
    raw = _write_qr(tags)
    parse_qr(raw)
    return raw


def make_poisoned_vietqr(
    payload: str | bytes,
    *,
    bank_bin: str | None = None,
    account_number: str | None = None,
) -> str:
    """Build a test variant that changes the destination while retaining other QR fields."""
    qr = parse_qr(payload)
    if qr.format != "vietqr":
        raise QrError("Changing the destination requires a VietQR payload")

    tags = qr.tags.copy()
    merchant_account = _read_tlv(tags["38"], "38")
    recipient = _read_tlv(merchant_account["01"], "38.01")
    new_bin = recipient["00"] if bank_bin is None else bank_bin
    new_account = recipient["01"] if account_number is None else account_number
    _validate_destination(new_bin, new_account)
    if (new_bin, new_account) == (recipient["00"], recipient["01"]):
        raise QrError("The bank BIN or account number must change")

    recipient.update({"00": new_bin, "01": new_account})
    merchant_account["01"] = _write_tlv(recipient)
    tags["38"] = _write_tlv(merchant_account)
    del tags["63"]
    return _write_qr(tags)
