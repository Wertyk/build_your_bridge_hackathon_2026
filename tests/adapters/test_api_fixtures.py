import json
import subprocess
import sys
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from shutil import copy2

import pytest
from pydantic import TypeAdapter

from countersign.adapters.http.dto import Batch, Invoice, Passport, PayoutEvent, VopOutcome
from countersign.adapters.replay.gaian import RecordedPayeeLookup
from countersign.domain.qr import parse_qr
from countersign.domain.vop import BankDetails

PROJECT = Path(__file__).resolve().parents[2]
FIXTURES = PROJECT / "tests/fixtures"
API = FIXTURES / "api"
INVOICES = API / "invoices.json"
RECORDING = FIXTURES / "gaian/live/demo-parseqr.json"
BUILDER = "scripts/build_api_fixtures.py"
PAYOUT_RECORD = "api/live/e2e-payout-record.json"
TRANSCRIPT = "api/live/e2e-cli-transcript.txt"
GAIAN_STATUS = "gaian/live/e2e-order-status.json"
FYSTACK_STATUS = "fystack/live/e2e-withdrawal-status.json"
TRANSACTIONS = "stellar/live/e2e-transactions.json"
REFLECTOR = "reflector/live/simulate.json"


def _read_record(path):
    return json.loads((FIXTURES / path).read_bytes())


def _generate(project, output_dir):
    return subprocess.run(
        [sys.executable, str(project / BUILDER), "--output-dir", str(output_dir)],
        cwd=output_dir.parent,
        check=False,
        capture_output=True,
        text=True,
    )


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
            str(PROJECT / BUILDER),
            "--output",
            str(generated),
        ],
        cwd=tmp_path,
        check=True,
    )
    assert INVOICES.read_bytes() == generated.read_bytes(), (
        "Invoice fixtures are stale. Run scripts/build_api_fixtures.py."
    )


def test_batch_and_passport_use_the_matching_invoice_and_recorded_payment_terms():
    batch = Batch.model_validate_json((API / "batch.json").read_bytes())
    passport = Passport.model_validate_json((API / "passport.json").read_bytes())
    match, *_ = TypeAdapter(list[Invoice]).validate_json(INVOICES.read_bytes())
    payout = _read_record(PAYOUT_RECORD)
    gaian = _read_record(GAIAN_STATUS)
    fystack = _read_record(FYSTACK_STATUS)
    horizon = _read_record(TRANSACTIONS)
    (approval,) = [row for row in fystack["withdrawal_approvals"] if row["status"] == "APPROVED"]

    assert (batch.id, batch.invoice_ids, batch.status) == ("batch-match", [match.id], "paid")
    assert batch.payout_id == payout["id"]
    assert batch.ceiling_usdc == payout["approved_ceiling"]
    assert batch.required_approvals == match.vop.required_approvals == 1
    assert len(batch.approvals) == 1
    assert batch.approvals[0].approver == "Treasury approver (Fystack)"
    assert batch.approvals[0].source == "fystack"
    assert batch.approvals[0].at == datetime.fromisoformat(approval["updated_at"])
    assert batch.quote is not None
    assert batch.quote.model_dump(by_alias=False) == {
        **payout["quote"],
        "expires_at": datetime.fromisoformat(payout["quote"]["expires_at"]),
    }

    assert passport.payout_id == payout["id"] == passport.invoice_hash
    assert passport.invoice_hash == match.invoice_hash == sha256(payout["qr"].encode()).hexdigest()
    assert passport.vop == match.vop
    assert passport.approvals == batch.approvals
    assert passport.treasury_to_vault_tx == horizon["treasury_to_vault"]["hash"]
    assert passport.vault_to_gaian_tx == horizon["vault_to_gaian"]["hash"]
    assert passport.memo == payout["order"]["memo"] == horizon["vault_to_gaian"]["memo"]
    explorer = "https://stellar.expert/explorer/testnet/tx"
    assert passport.treasury_to_vault_url == f"{explorer}/{passport.treasury_to_vault_tx}"
    assert passport.vault_to_gaian_url == f"{explorer}/{passport.vault_to_gaian_tx}"
    assert passport.order_id == gaian["orderId"] == payout["order"]["id"]
    assert passport.fiat_amount == payout["fiat_amount"] == f"{gaian['fiatAmount']:.7f}"
    assert passport.fiat_currency == gaian["fiatCurrency"] == match.currency
    assert passport.usdc_amount == payout["order"]["settlement_amount"] == "95.8447980"
    assert passport.fx.model_dump(by_alias=False) == {
        "source": "none",
        "rate": None,
        "gaian_rate": gaian["exchangeRate"],
        "effective_rate": format(
            (Decimal(passport.fiat_amount) / Decimal(passport.usdc_amount)).quantize(
                Decimal("0.0001")
            ),
            "f",
        ),
        "spread_bps": None,
        "at": None,
    }
    assert passport.status_sources.model_dump() == {
        "stellar": "Horizon testnet",
        "gaian": "Gaian sandbox order status",
    }
    assert passport.invoice_number == match.invoice_number
    assert passport.supplier_name == match.supplier_name
    assert passport.paid_at == datetime.fromisoformat(gaian["updatedAt"])
    paid_at = passport.paid_at.isoformat().replace("+00:00", "Z")
    assert passport.reference_line == (
        f"invoice {match.invoice_number} · supplier {match.supplier_name} · paid {paid_at} · "
        f"order {gaian['orderId']} · vault-tx {horizon['vault_to_gaian']['hash']} · "
        f"treasury-tx {horizon['treasury_to_vault']['hash']} · "
        "2450000 VND · 95.8447980 USDC · completed"
    )


def test_awaiting_approval_fixture_uses_the_same_recorded_batch():
    approval_json = (API / "batch-awaiting-approval.json").read_bytes()
    awaiting = Batch.model_validate_json(approval_json)
    paid = Batch.model_validate_json((API / "batch.json").read_bytes())

    assert awaiting.status == "awaiting_approval"
    assert awaiting.approvals == []
    assert awaiting.payout_id is None
    assert json.loads(approval_json)["payoutId"] is None
    assert awaiting.rows[0].model_dump(mode="json") == {
        "invoiceId": paid.rows[0].invoice_id,
        "payoutId": None,
        "state": None,
        "outcome": None,
    }
    assert paid.rows[0].payout_id == paid.payout_id
    assert paid.rows[0].outcome == "completed"
    state_fields = {"status", "approvals", "payout_id", "rows"}
    assert awaiting.model_dump(exclude=state_fields) == paid.model_dump(exclude=state_fields)


def test_payout_events_follow_recorded_sequence_and_clocks():
    events = TypeAdapter(list[PayoutEvent]).validate_json((API / "payout-events.json").read_bytes())
    payout = _read_record(PAYOUT_RECORD)
    gaian = _read_record(GAIAN_STATUS)
    horizon = _read_record(TRANSACTIONS)
    payment_at = horizon["vault_to_gaian"]["created_at"]
    order_id = gaian["orderId"]
    tx_hash = horizon["vault_to_gaian"]["hash"]

    expected = [
        ("withdrawal_requested", "none", "none", payout["withdrawal_started_at"], None, None),
        (
            "vault_funded",
            "none",
            "none",
            horizon["treasury_to_vault"]["created_at"],
            None,
            horizon["treasury_to_vault"]["hash"],
        ),
        ("quoted", "none", "none", gaian["createdAt"], None, None),
        ("ordered", "none", "awaiting_deposit", gaian["createdAt"], order_id, None),
        ("xdr_verified", "none", "awaiting_deposit", payment_at, order_id, None),
        ("signed", "none", "awaiting_deposit", payment_at, order_id, tx_hash),
        ("submitted", "submitted", "awaiting_deposit", payment_at, order_id, tx_hash),
        ("submitted", "confirmed", "awaiting_deposit", payment_at, order_id, tx_hash),
        ("gaian_verified", "confirmed", "processing", gaian["updatedAt"], order_id, tx_hash),
        ("completed", "confirmed", "completed", gaian["updatedAt"], order_id, tx_hash),
        (
            "remainder_returned",
            "confirmed",
            "completed",
            horizon["remainder"]["created_at"],
            order_id,
            horizon["remainder"]["hash"],
        ),
    ]
    assert [
        (
            event.step,
            event.stellar_status,
            event.gaian_status,
            event.at,
            event.order_id,
            event.tx_hash,
        )
        for event in events
    ] == [
        (step, stellar, gaian, datetime.fromisoformat(at), order, tx)
        for step, stellar, gaian, at, order, tx in expected
    ]
    assert all(event.payout_id == payout["id"] and event.message is None for event in events)

    (verified,) = [event for event in events if event.xdr_checks is not None]
    assert verified.step == "xdr_verified"
    checks = {check.name: check for check in verified.xdr_checks}
    assert len(verified.xdr_checks) == len(checks) == 10
    assert set(checks) == {
        "network",
        "operation_count",
        "operation_type",
        "source",
        "destination",
        "asset",
        "amount",
        "memo_type",
        "memo",
        "timebounds",
    }
    assert all(check.ok for check in checks.values())
    assert checks["memo"].actual == checks["memo"].expected == payout["order"]["memo"]
    assert checks["asset"].actual == ("USDC", payout["rail"]["usdc_issuer"])
    assert (
        checks["amount"].actual == checks["amount"].expected == payout["order"]["settlement_amount"]
    )
    assert checks["destination"].actual == gaian["depositAddress"]


def test_all_api_fixtures_are_current(tmp_path):
    generated = tmp_path / "api"
    result = _generate(PROJECT, generated)
    assert result.returncode == 0, result.stderr
    names = {
        "invoices.json",
        "suppliers.json",
        "batch.json",
        "batches.json",
        "batch-awaiting-approval.json",
        "payout-events.json",
        "payout-summary.json",
        "passport.json",
        "passports.json",
    }
    assert {path.name for path in generated.iterdir()} == names
    for name in sorted(names):
        assert (API / name).read_bytes() == (generated / name).read_bytes(), (
            f"{name} is stale. Run scripts/build_api_fixtures.py."
        )


@pytest.fixture
def copied_recordings(tmp_path):
    for path in (
        PROJECT / BUILDER,
        PROJECT / "demo/invoices.json",
        PROJECT / "demo/registry.json",
        RECORDING,
        *(
            FIXTURES / name
            for name in (
                PAYOUT_RECORD,
                TRANSCRIPT,
                GAIAN_STATUS,
                FYSTACK_STATUS,
                TRANSACTIONS,
                REFLECTOR,
            )
        ),
    ):
        copied = tmp_path / path.relative_to(PROJECT)
        copied.parent.mkdir(parents=True, exist_ok=True)
        copy2(path, copied)
    return tmp_path / FIXTURES.relative_to(PROJECT)


@pytest.mark.parametrize(
    ("source", "keys", "replacement", "error"),
    [
        (FYSTACK_STATUS, ("transaction", "tx_hash"), "different", "withdrawal transaction hash"),
        (PAYOUT_RECORD, ("payment", "tx_hash"), "different", "payment transaction hash"),
        (TRANSACTIONS, ("remainder", "hash"), "different", "remainder transaction hash"),
        (GAIAN_STATUS, ("orderId",), "different", "Gaian order ID"),
        (TRANSACTIONS, ("vault_to_gaian", "memo"), "different", "payment memo"),
        (GAIAN_STATUS, ("fiatAmount",), 1, "fiat amount"),
        (GAIAN_STATUS, ("settlementAmount",), "95.844797", "settlement amount"),
        (FYSTACK_STATUS, ("amount",), "99.0000000", "withdrawal amount"),
        (TRANSACTIONS, ("remainder", "operations", 0, "amount"), "4.1552021", "remainder amount"),
    ],
)
def test_builder_rejects_conflicting_recordings(
    tmp_path, copied_recordings, source, keys, replacement, error
):
    record = _read_record(source)
    target = record
    for key in keys[:-1]:
        target = target[key]
    target[keys[-1]] = replacement
    (copied_recordings / source).write_text(json.dumps(record))

    output = tmp_path / "output"
    result = _generate(tmp_path, output)
    assert result.returncode != 0
    assert error in result.stderr
    assert not output.exists()


def test_builder_rejects_xdr_when_the_guard_disagrees_with_the_order(tmp_path, copied_recordings):
    record = _read_record(PAYOUT_RECORD)
    record["payment"]["xdr"] = record["remainder"]["xdr"]
    (copied_recordings / PAYOUT_RECORD).write_text(json.dumps(record))

    output = tmp_path / "output"
    result = _generate(tmp_path, output)
    assert result.returncode != 0
    assert "Recorded payment XDR failed the guard: destination, amount, memo" in result.stderr
    assert not output.exists()


def test_builder_rejects_wrong_order_id_in_transcript(tmp_path, copied_recordings):
    transcript = copied_recordings / TRANSCRIPT
    order_id = _read_record(GAIAN_STATUS)["orderId"]
    transcript.write_text(transcript.read_text().replace(f"orderId={order_id}", "orderId=wrong", 1))

    output = tmp_path / "output"
    result = _generate(tmp_path, output)
    assert result.returncode != 0
    assert "CLI ordered order ID" in result.stderr
    assert not output.exists()
