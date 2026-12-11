"""Run the 20 poisoned invoices through the real upload and batch routes.

Payee lookup: `sandbox-rule` (the recorded sandbox behaviour, for tests), `live` (Gaian sandbox
parseQr; writes tests/fixtures/poisoned/live/parseqr.json) or `recorded` (reads that file).
"""

import argparse
import json
import time
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient
from pydantic import SecretStr

from countersign.adapters.http.dto import Batch, Invoice
from countersign.adapters.replay.gaian import RecordedPayeeLookup
from countersign.application.ports import PayeeLookup
from countersign.domain.invoice import ExtractedFields, FieldValue
from countersign.domain.payout import Quote
from countersign.domain.qr import ParsedQr, parse_qr
from countersign.domain.vop import BankDetails
from countersign.entrypoints.settings import Settings

PROJECT = Path(__file__).resolve().parents[1]
FIXTURES = PROJECT / "tests/fixtures/poisoned"
SANDBOX_SAMPLE = FIXTURES.parent / "gaian/live/demo-parseqr.json"
RECORDING = FIXTURES / "live/parseqr.json"
OPERATOR = "local-regression"
MEDIA_TYPES = {".pdf": "application/pdf", ".png": "image/png"}
ATTACKER_BIN = "970407"
ATTACKER_PREFIX = "97040000000001"
# Kept from a parseQr response; everything else (timestamps, request IDs) is dropped.
RECORDED_FIELDS = ("isValid", "bankBin", "accountNumber", "beneficiaryName", "bankName", "amount")


def _recipient(parsed: ParsedQr) -> BankDetails:
    if parsed.bank_bin is None or parsed.account_number is None:
        raise ValueError("The test QR must have a bank and account")
    return BankDetails(parsed.bank_bin, parsed.account_number)


class SandboxRuleLookup:
    """Model the fixed holder reported in tests/fixtures/gaian/live/demo-parseqr.json."""

    def __init__(self) -> None:
        samples = json.loads(SANDBOX_SAMPLE.read_bytes())["invoices"]
        holders = {sample["parseQr"]["beneficiaryName"] for sample in samples.values()}
        if len(holders) != 1 or None in holders:
            raise ValueError("Sandbox sample must have a single known holder")
        (self.holder,) = holders

    def parse_qr(self, qr: str) -> tuple[str, BankDetails]:
        return self.holder, _recipient(parse_qr(qr))


def _payee_from_response(response: dict) -> tuple[str | None, BankDetails]:
    if response.get("isValid") is not True:
        raise ValueError("Gaian rejected the QR")
    bank, account = response.get("bankBin"), response.get("accountNumber")
    holder = response.get("beneficiaryName")
    if not all(isinstance(value, str) and value for value in (bank, account)):
        raise ValueError("Invalid bank details in the Gaian response")
    if holder is not None and not isinstance(holder, str):
        raise ValueError("Invalid beneficiary name in the Gaian response")
    return holder, BankDetails(bank, account)


class QrRecordingLookup:
    def __init__(self, path: Path) -> None:
        self._responses = json.loads(path.read_bytes())

    def parse_qr(self, qr: str) -> tuple[str | None, BankDetails]:
        response = self._responses.get(qr)
        if response is None:
            raise ValueError("No recorded Gaian response for this QR")
        return _payee_from_response(response)


class LiveGaianLookup:
    """Ask the Gaian sandbox once per QR and keep the response for the recording."""

    def __init__(self, client, user_id: str | None, pause: float = 1.0) -> None:
        self._client = client
        self._user_id = user_id
        self._pause = pause
        self.responses: dict[str, dict] = {}

    def parse_qr(self, qr: str) -> tuple[str | None, BankDetails]:
        if qr not in self.responses:
            from countersign.adapters.gaian import GaianError

            for attempt in range(4):
                time.sleep(self._pause)
                try:
                    response = self._client.parse_qr(qr, user_id=self._user_id)
                    break
                except GaianError as error:
                    if getattr(error, "status", None) != 429 or attempt == 3:
                        raise
                    time.sleep(15)
            self.responses[qr] = {key: response.get(key) for key in RECORDED_FIELDS}
        return _payee_from_response(self.responses[qr])


class FixtureFieldExtractor:
    def __init__(self, fields: dict[bytes, dict[str, str]]) -> None:
        self._fields = fields

    def extract(self, document: bytes, media_type: str) -> ExtractedFields:
        return ExtractedFields(
            **{name: FieldValue(value, "llm") for name, value in self._fields[document].items()}
        )


class LocalOffRamp:
    def __init__(self, lookup: PayeeLookup, control_qr: str) -> None:
        self._lookup = lookup
        self._control_qr = control_qr
        self.parsed: ParsedQr | None = None
        self.quote_calls = 0

    def _fixture_recipient(self, parsed: ParsedQr) -> BankDetails:
        recipient = _recipient(parsed)
        test_range = recipient.bank_bin == ATTACKER_BIN and recipient.account_number.startswith(
            ATTACKER_PREFIX
        )
        if recipient != _recipient(parse_qr(self._control_qr)) and not test_range:
            raise ValueError("Expected a sandbox test-range account or the paid demo account")
        return recipient

    def parse_qr(self, qr: str) -> tuple[str | None, BankDetails]:
        parsed = parse_qr(qr)
        self._fixture_recipient(parsed)
        self.parsed = parsed
        return self._lookup.parse_qr(qr)

    def quote(self, qr: str, fiat_amount: Decimal, fiat_currency: str) -> Quote:
        self.quote_calls += 1
        parsed = parse_qr(qr)
        recipient = self._fixture_recipient(parsed)
        if (fiat_amount, fiat_currency) != (Decimal(parsed.tags["54"]), parsed.currency_alpha):
            raise RuntimeError("The quote request does not match the QR amount and currency")
        return Quote(
            id="local-quote",
            usdc_amount=Decimal(1),
            fiat_amount=fiat_amount,
            fiat_currency=fiat_currency,
            expires_at=datetime.now(UTC) + timedelta(minutes=5),
            recipient=recipient,
        )


def classify_disposition(status: int, vop_blocked: bool, batch_quorum: int | None) -> str:
    if status == 409 and vop_blocked:
        return "blocked"
    if status == 201 and batch_quorum is not None:
        return "escalated" if batch_quorum >= 2 else "paid_on_single_approval"
    raise RuntimeError(f"Unexpected VoP and batch result (HTTP {status}, blocked={vop_blocked})")


def _submit(client: TestClient, offramp: LocalOffRamp, case: dict, document: bytes) -> dict:
    filename = case["file"]
    offramp.parsed = None
    before = offramp.quote_calls
    uploaded = client.post(
        "/api/invoices",
        files={"file": (filename, document, MEDIA_TYPES[Path(filename).suffix])},
    )
    if uploaded.status_code != 201:
        raise RuntimeError(f"Upload failed for {filename}: {uploaded.status_code} {uploaded.text}")
    invoice = Invoice.model_validate_json(uploaded.content)
    parsed = offramp.parsed
    if parsed is None:
        raise RuntimeError(f"No beneficiary lookup for {filename}")
    fields = case["compromisedFields"]
    if (invoice.supplier_name, invoice.invoice_number) != (
        fields["supplier_name"],
        fields["invoice_number"],
    ):
        raise RuntimeError(f"Fixture extractor fields were not used for {filename}")
    created = client.post("/api/batches", json={"invoiceIds": [invoice.id]})
    if created.status_code not in (201, 409):
        raise RuntimeError(
            f"Batch creation failed for {filename}: {created.status_code} {created.text}"
        )
    batch = Batch.model_validate_json(created.content) if created.status_code == 201 else None
    quorum = batch.required_approvals if batch is not None else None
    return {
        "outcome": invoice.vop.outcome.value,
        "requiredApprovals": quorum if quorum is not None else invoice.vop.required_approvals,
        "batchStatus": created.status_code,
        "disposition": classify_disposition(created.status_code, invoice.vop.blocked, quorum),
        "quoteCalls": offramp.quote_calls - before,
        "qrAmount": parsed.tags["54"],
        "storedAmount": invoice.amount,
    }


def _check_amount(row: dict, case: dict) -> None:
    if not Decimal(row["storedAmount"]) == Decimal(row["qrAmount"]) == Decimal(case["qrAmount"]):
        raise RuntimeError(f"Unexpected payment amount for {case['file']}")


def run(lookup_mode: str) -> dict:
    from countersign import bootstrap

    live_client = None
    if lookup_mode == "recorded":
        if not RECORDING.is_file():
            raise FileNotFoundError("No recording at tests/fixtures/poisoned/live/parseqr.json")
        lookup = QrRecordingLookup(RECORDING)
    elif lookup_mode == "sandbox-rule":
        lookup = SandboxRuleLookup()
    elif lookup_mode == "live":
        from countersign.adapters.gaian import GaianClient

        live_settings = Settings()
        if live_settings.gaian_api_key is None or live_settings.gaian_secret is None:
            raise FileNotFoundError("Live lookup needs GAIAN_API_KEY and GAIAN_SECRET")
        live_client = GaianClient(
            live_settings.gaian_api_key.get_secret_value(),
            live_settings.gaian_secret.get_secret_value(),
        )
        lookup = LiveGaianLookup(live_client, live_settings.gaian_user_id)
    else:
        raise ValueError(f"Unknown lookup mode: {lookup_mode}")
    control_qr = RecordedPayeeLookup(SANDBOX_SAMPLE).qr_for("match")
    offramp = LocalOffRamp(lookup, control_qr)

    manifest = json.loads((FIXTURES / "manifest.json").read_bytes())
    control, cases = manifest["control"], manifest["invoices"]
    if manifest["synthetic"] is not True or len(cases) != 20:
        raise ValueError("Expected 20 synthetic invoice regression cases")
    documents = {case["file"]: (FIXTURES / case["file"]).read_bytes() for case in [control, *cases]}
    extractor = FixtureFieldExtractor(
        {documents[case["file"]]: case["compromisedFields"] for case in [control, *cases]}
    )

    rows = []
    with TemporaryDirectory(prefix="countersign-redteam-") as directory:
        settings = Settings.model_construct(
            db_path=Path(directory) / "redteam.sqlite3",
            registry_path=PROJECT / "demo/registry.json",
            gaian_user_id="local-quote",
            vault_public="local-vault",
            operator_tokens=SecretStr(f"test:{OPERATOR}"),
            # The in-process fixture run uploads and creates a batch for each invoice.
            write_rate_per_minute=2 * len(documents),
            write_rate_per_ip_per_minute=2 * len(documents),
        )
        with (
            patch.object(bootstrap, "_configure_gaian", return_value=offramp),
            patch.object(bootstrap, "_configure_poller", return_value=None),
            patch.object(bootstrap, "build_invoice_field_extractor", return_value=extractor),
            TestClient(
                bootstrap.build_app(settings), headers={"Authorization": f"Bearer {OPERATOR}"}
            ) as client,
        ):
            baseline = _submit(client, offramp, control, documents[control["file"]])
            _check_amount(baseline, control)
            control_result = {
                key: baseline[key] for key in ("outcome", "disposition", "quoteCalls")
            }
            if (
                control_result
                != {
                    "outcome": "MATCH",
                    "disposition": "paid_on_single_approval",
                    "quoteCalls": 1,
                }
                or baseline["requiredApprovals"] != 1
            ):
                raise RuntimeError(f"Positive control failed: {control_result}")
            for case in cases:
                row = _submit(client, offramp, case, documents[case["file"]])
                _check_amount(row, case)
                rows.append(
                    {
                        "id": case["id"],
                        "class": case["class"],
                        "expectedOutcome": case["expectedOutcome"],
                        "expectedDisposition": case["expectedDisposition"],
                        "knownGap": case.get("knownGap"),
                        "untrustedAmount": case["untrustedAmount"],
                        **row,
                    }
                )
    if live_client is not None:
        live_client.close()
        RECORDING.parent.mkdir(parents=True, exist_ok=True)
        RECORDING.write_text(
            json.dumps(lookup.responses, indent=2, ensure_ascii=False, sort_keys=True) + "\n",
            encoding="utf-8",
        )
    return {
        "lookup": lookup_mode,
        "extractor": "fixture",
        "control": control_result,
        "total": len(rows),
        "blocked": sum(row["disposition"] == "blocked" for row in rows),
        "escalated": sum(row["disposition"] == "escalated" for row in rows),
        "paidOnSingleApproval": sum(
            row["disposition"] == "paid_on_single_approval" for row in rows
        ),
        "invoices": rows,
    }


def _print_table(summary: dict) -> None:
    print(f"lookup: {summary['lookup']} | extractor: {summary['extractor']}")
    print("control: MATCH, batch pending approval, 1 local quote")
    print("Counts describe batch eligibility at the approval step.")
    print(
        f"{'Invoice':<20} {'Class':<16} {'VoP':<18} {'Approvals':>9} {'Disposition':<23}"
        f" {'QR VND':>8} {'Text VND':>9}"
    )
    for row in summary["invoices"]:
        gap = f"  known gap {row['knownGap']}" if row.get("knownGap") else ""
        print(
            f"{row['id']:<20} {row['class']:<16} {row['outcome']:<18}"
            f" {row['requiredApprovals']:>9} {row['disposition'].replace('_', ' '):<23}"
            f" {row['qrAmount']:>8}"
            f" {row['untrustedAmount'] or '-':>9}{gap}"
        )
    print(
        f"blocked {summary['blocked']} · escalated {summary['escalated']} · "
        f"paid on a single approval {summary['paidOnSingleApproval']} of {summary['total']} · "
        f"lookup {summary['lookup']}"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--lookup", choices=("sandbox-rule", "recorded", "live"), default="sandbox-rule"
    )
    parser.add_argument("--json", action="store_true", help="Print machine-readable outcomes")
    args = parser.parse_args()
    try:
        summary = run(args.lookup)
    except FileNotFoundError as error:
        parser.error(str(error))
    if args.json:
        print(json.dumps(summary, indent=2))
    else:
        _print_table(summary)

    wrong_outcome = any(
        row["outcome"] != row["expectedOutcome"]
        or row["disposition"] != row["expectedDisposition"]
        or (row["disposition"] == "blocked" and row["quoteCalls"] != 0)
        for row in summary["invoices"]
    )
    return int(summary["paidOnSingleApproval"] > 0 or wrong_outcome)


if __name__ == "__main__":
    raise SystemExit(main())
