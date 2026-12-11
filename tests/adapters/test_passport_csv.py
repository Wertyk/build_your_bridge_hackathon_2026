import csv
import io
import json
from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from countersign.adapters.http.dto import Passport
from countersign.adapters.http.mapping import map_payment_passport
from countersign.adapters.http.passport_csv import export_passports_csv
from countersign.application.read_payouts import ReturnedRemainder
from countersign.domain.passport import FxComparison, OracleRate, PassportApproval, PaymentPassport
from countersign.domain.vop import BankDetails, Supplier, verify_payee

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def test_passport_csv_exports_every_wire_field_and_quotes_special_characters():
    wire = json.loads((FIXTURES / "api/passport.json").read_bytes())
    passport = Passport.model_validate(wire)
    second = passport.model_copy(
        update={
            "reference_line": 'order, "two"\r\nnext line',
            "memo": None,
            "treasury_to_vault_url": None,
            "vault_to_gaian_url": None,
        }
    )

    exported = export_passports_csv([passport, second])
    first, quoted = csv.DictReader(io.StringIO(exported, newline=""))

    decoded = dict(first)
    for column in (
        "vop.registeredAccounts",
        "vop.nameDiff.invoice",
        "vop.nameDiff.bank",
        "approvals",
    ):
        decoded[column] = json.loads(first[column])
    assert decoded == {
        "payoutId": wire["payoutId"],
        "invoiceHash": wire["invoiceHash"],
        "invoice_number": wire["invoiceNumber"],
        "supplier": wire["supplierName"],
        "paid_at": wire["paidAt"],
        "holderName": wire["holderName"],
        "vop.outcome": wire["vop"]["outcome"],
        "vop.requiredApprovals": str(wire["vop"]["requiredApprovals"]),
        "vop.blocked": "false",
        "vop.similarity": str(wire["vop"]["similarity"]),
        "vop.invoiceName": wire["vop"]["invoiceName"],
        "vop.bankName": wire["vop"]["bankName"],
        "vop.bankNameSupplier": "",
        "vop.bankNameSupplierAccountOnFile": "true",
        "vop.registeredAccounts": wire["vop"]["registeredAccounts"],
        "vop.nameDiff.invoice": wire["vop"]["nameDiff"]["invoice"],
        "vop.nameDiff.bank": wire["vop"]["nameDiff"]["bank"],
        "approvals": wire["approvals"],
        "treasuryToVaultTx": wire["treasuryToVaultTx"],
        "vaultToGaianTx": wire["vaultToGaianTx"],
        "orderId": wire["orderId"],
        "memo": wire["memo"],
        "treasuryToVaultUrl": wire["treasuryToVaultUrl"],
        "vaultToGaianUrl": wire["vaultToGaianUrl"],
        "fiatAmount": wire["fiatAmount"],
        "fiatCurrency": wire["fiatCurrency"],
        "usdcAmount": wire["usdcAmount"],
        "remainderUsdc": wire["remainderUsdc"],
        "remainderTx": wire["remainderTx"],
        "remainderUrl": wire["remainderUrl"],
        "fx.source": "none",
        "fx.rate": "",
        "fx.gaianRate": wire["fx"]["gaianRate"],
        "fx.effectiveRate": wire["fx"]["effectiveRate"],
        "fx.spreadBps": "",
        "fx.at": "",
        "statusSources.stellar": wire["statusSources"]["stellar"],
        "statusSources.gaian": wire["statusSources"]["gaian"],
        "referenceLine": wire["referenceLine"],
    }
    assert quoted == {
        **first,
        "referenceLine": second.reference_line,
        "memo": "",
        "treasuryToVaultUrl": "",
        "vaultToGaianUrl": "",
    }
    assert '"order, ""two""\r\nnext line"\r\n' in exported
    assert export_passports_csv([]) == exported.splitlines()[0] + "\r\n"


def test_map_payment_passport_matches_the_existing_wire_contract():
    expected = Passport.model_validate_json((FIXTURES / "api/passport.json").read_bytes())
    assert expected.memo is not None
    bank = BankDetails("970407", "0000018")
    vop = verify_payee(
        invoice_name=expected.vop.invoice_name,
        bank_name=expected.vop.bank_name,
        bank_details=bank,
        suppliers=[Supplier(expected.vop.invoice_name, (bank,))],
        invoice_hash=expected.invoice_hash,
        seen_invoice_hashes=frozenset(),
    )
    gaian_rate = Decimal(expected.fx.gaian_rate)
    passport = PaymentPassport(
        payout_id=expected.payout_id,
        invoice_hash=expected.invoice_hash,
        invoice_number=expected.invoice_number,
        supplier_name=expected.supplier_name,
        paid_at=expected.paid_at,
        vop=vop,
        approvals=tuple(
            PassportApproval(item.approver, item.at, item.source, item.kind)
            for item in expected.approvals
        ),
        treasury_to_vault_tx=expected.treasury_to_vault_tx,
        vault_to_gaian_tx=expected.vault_to_gaian_tx,
        order_id=expected.order_id,
        fiat_amount=Decimal(expected.fiat_amount),
        fiat_currency=expected.fiat_currency,
        usdc_amount=Decimal(expected.usdc_amount),
        gaian_rate=gaian_rate,
        effective_rate=Decimal(expected.fx.effective_rate),
        holder_name=expected.holder_name,
        fx=FxComparison.compare(gaian_rate, None),
        stellar_source=expected.status_sources.stellar,
        gaian_source=expected.status_sources.gaian,
        memo=expected.memo,
        network_passphrase="Test SDF Network ; September 2015",
    )
    assert expected.remainder_usdc is not None and expected.remainder_tx is not None
    remainder = ReturnedRemainder(Decimal(expected.remainder_usdc), expected.remainder_tx)
    assert map_payment_passport(passport, remainder) == expected
    assert map_payment_passport(passport, None).remainder_tx is None
    assert (
        map_payment_passport(replace(passport, network_passphrase=None), remainder).remainder_url
        is None
    )

    at = datetime.fromisoformat("2026-12-10T18:45:00+00:00")
    fx = FxComparison.compare(Decimal("62.8"), OracleRate(Decimal("0.016"), at))
    php = replace(passport, fiat_currency="PHP", gaian_rate=fx.gaian_rate, fx=fx)
    wire = map_payment_passport(php)
    assert wire.fx.rate == "62.5"
    assert wire.fx.gaian_rate == "62.8"
    assert wire.fx.spread_bps == 48.0
    assert wire.fx.at == at
    (row,) = csv.DictReader(io.StringIO(export_passports_csv([wire]), newline=""))
    assert (row["fx.source"], row["fx.rate"], row["fx.gaianRate"]) == ("reflector", "62.5", "62.8")
    assert (row["remainderUsdc"], row["remainderTx"], row["remainderUrl"]) == ("", "", "")
    assert (row["fx.spreadBps"], row["fx.at"]) == ("48.0", "2026-12-10T18:45:00Z")
