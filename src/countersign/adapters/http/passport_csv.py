"""Export the passport wire fields as RFC 4180 CSV."""

import csv
import json
from collections.abc import Iterable
from io import StringIO

from .dto import Passport

_COLUMN_NAMES = {"invoiceNumber": "invoice_number", "supplierName": "supplier", "paidAt": "paid_at"}
_COLUMNS = (
    "payoutId",
    "invoiceHash",
    "invoice_number",
    "supplier",
    "paid_at",
    "holderName",
    "vop.outcome",
    "vop.requiredApprovals",
    "vop.blocked",
    "vop.similarity",
    "vop.invoiceName",
    "vop.bankName",
    "vop.bankNameSupplier",
    "vop.bankNameSupplierAccountOnFile",
    "vop.registeredAccounts",
    "vop.nameDiff.invoice",
    "vop.nameDiff.bank",
    "approvals",
    "treasuryToVaultTx",
    "vaultToGaianTx",
    "orderId",
    "memo",
    "treasuryToVaultUrl",
    "vaultToGaianUrl",
    "fiatAmount",
    "fiatCurrency",
    "usdcAmount",
    "remainderUsdc",
    "remainderTx",
    "remainderUrl",
    "fx.source",
    "fx.rate",
    "fx.gaianRate",
    "fx.effectiveRate",
    "fx.spreadBps",
    "fx.at",
    "statusSources.stellar",
    "statusSources.gaian",
    "referenceLine",
)


def _flatten(values: dict[str, object], prefix: str = "") -> dict[str, object]:
    row: dict[str, object] = {}
    for key, value in values.items():
        column = f"{prefix}{key}"
        column = _COLUMN_NAMES.get(column, column)
        if isinstance(value, dict):
            row.update(_flatten(value, f"{column}."))
        elif isinstance(value, (list, bool)):
            row[column] = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        else:
            row[column] = value
    return row


def export_passports_csv(passports: Iterable[Passport]) -> str:
    """Write dotted keys, JSON arrays with approval sources and kinds, and empty cells for nulls."""
    output = StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=_COLUMNS)
    writer.writeheader()
    writer.writerows(
        _flatten(passport.model_dump(mode="json", by_alias=True)) for passport in passports
    )
    return output.getvalue()
