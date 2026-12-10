import json
import subprocess
import sys
from hashlib import sha256
from pathlib import Path

import pytest
from pydantic import TypeAdapter

from countersign.adapters.http.dto import Invoice, VopOutcome
from countersign.adapters.replay.gaian import RecordedPayeeLookup
from countersign.domain.qr import parse_qr
from countersign.domain.vop import BankDetails

PROJECT = Path(__file__).resolve().parents[2]
INVOICES = PROJECT / "tests/fixtures/api/invoices.json"
RECORDING = PROJECT / "tests/fixtures/gaian/live/demo-parseqr.json"


def test_recorded_payee_lookup_requires_exact_qr():
    lookup = RecordedPayeeLookup(RECORDING)
    record = json.loads(RECORDING.read_bytes())["invoices"]["match"]
    qr = record["qrString"]
    response = record["parseQr"]

    assert lookup.parse_qr(qr) == (
        response["beneficiaryName"],
        BankDetails(response["bankBin"], response["accountNumber"]),
    )
    with pytest.raises(ValueError, match="No recorded Gaian parseQr response"):
        lookup.parse_qr(f"{qr} ")


def test_invoice_fixtures_validate_and_cover_demo_outcomes():
    invoices = TypeAdapter(list[Invoice]).validate_json(INVOICES.read_bytes())
    assert [
        (invoice.id, invoice.vop.outcome, invoice.vop.required_approvals, invoice.vop.blocked)
        for invoice in invoices
    ] == [
        ("match", VopOutcome.MATCH, 1, False),
        ("new_payee", VopOutcome.NEW_PAYEE, 2, False),
        ("details_changed", VopOutcome.DETAILS_CHANGED, 0, True),
    ]
    match, new_payee, details_changed = invoices
    assert match.vop.registered_accounts == [match.qr]
    assert new_payee.vop.similarity == 100
    assert new_payee.vop.registered_accounts == []
    assert not match.injected_text and not new_payee.injected_text
    assert details_changed.qr.bank_bin == "970407"
    assert [
        details.model_dump(by_alias=True) for details in details_changed.vop.registered_accounts
    ] == [{"bankBin": "970436", "account": "•••• 0001"}]
    (injected_text,) = details_changed.injected_text
    assert (injected_text.page, injected_text.ignored) == (1, True)


def test_invoice_fixtures_keep_recorded_payee_and_qr_terms():
    invoices = TypeAdapter(list[Invoice]).validate_json(INVOICES.read_bytes())
    records = json.loads(RECORDING.read_bytes())["invoices"]
    for invoice in invoices:
        record = records[invoice.id]
        qr = record["qrString"]
        parsed = parse_qr(qr)
        response = record["parseQr"]

        assert invoice.vop.bank_name == response["beneficiaryName"]
        assert invoice.qr.bank_bin == response["bankBin"] == parsed.bank_bin
        assert invoice.qr.account == f"•••• {response['accountNumber'][-4:]}"
        assert (invoice.amount, invoice.currency) == (f"{parsed.amount:.7f}", parsed.currency_alpha)
        assert invoice.invoice_number == parsed.purpose
        assert invoice.invoice_hash == sha256(qr.encode("utf-8")).hexdigest()


def test_invoice_fixtures_are_current(tmp_path):
    generated = tmp_path / "invoices.json"
    subprocess.run(
        [
            sys.executable,
            str(PROJECT / "scripts/build_api_fixtures.py"),
            "--output",
            str(generated),
        ],
        cwd=tmp_path,
        check=True,
    )
    assert INVOICES.read_bytes() == generated.read_bytes(), (
        "Invoice fixtures are stale. Run scripts/build_api_fixtures.py."
    )
