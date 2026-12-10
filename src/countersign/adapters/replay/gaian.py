"""Replay beneficiary lookups from recorded Gaian parseQr responses."""

import json
from pathlib import Path

from countersign.domain.vop import BankDetails


class RecordedPayeeLookup:
    def __init__(self, path: str | Path) -> None:
        invoices = json.loads(Path(path).read_bytes())["invoices"]
        self._qr_by_recording: dict[str, str] = {}
        self._payees_by_qr: dict[str, tuple[str | None, BankDetails]] = {}
        for recording, invoice in invoices.items():
            qr = invoice["qrString"]
            response = invoice["parseQr"]
            if qr in self._payees_by_qr:
                raise ValueError(f"Duplicate Gaian QR in recording {recording}")
            if response["isValid"] is not True:
                raise ValueError(f"Gaian rejected the QR in recording {recording}")
            bank_bin = response["bankBin"]
            account_number = response["accountNumber"]
            if not all(isinstance(value, str) and value for value in (bank_bin, account_number)):
                raise ValueError(f"Invalid Gaian bank details in recording {recording}")
            name = response["beneficiaryName"]
            if name is not None and not isinstance(name, str):
                raise ValueError(f"Invalid Gaian beneficiary name in recording {recording}")
            self._qr_by_recording[recording] = qr
            self._payees_by_qr[qr] = name, BankDetails(bank_bin, account_number)

    def qr_for(self, recording: str) -> str:
        return self._qr_by_recording[recording]

    def parse_qr(self, qr: str) -> tuple[str | None, BankDetails]:
        try:
            return self._payees_by_qr[qr]
        except KeyError:
            raise ValueError("No recorded Gaian parseQr response for the given QR") from None
