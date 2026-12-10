import importlib
import json
import subprocess
import sys
from collections import Counter
from contextlib import closing
from decimal import Decimal
from pathlib import Path

import pypdfium2 as pdfium
import pytest

from countersign.adapters.qr import PdfImageQrDecoder
from countersign.adapters.replay.gaian import RecordedPayeeLookup
from countersign.domain.qr import parse_qr

PROJECT = Path(__file__).resolve().parents[1]
FIXTURES = PROJECT / "tests/fixtures/poisoned"
CLASSES = ("untrusted-text", "qr-mismatch", "changed-details", "duplicate")
TECHNIQUES = {"visible-footer", "white-on-white", "one-point-font", "off-page", "under-qr-image"}
KNOWN_GAP = "TASK-61: duplicate detection by canonical payment identity"


def _script(name, *args):
    return subprocess.run(
        [sys.executable, str(PROJECT / "scripts" / name), *map(str, args)],
        cwd=PROJECT,
        capture_output=True,
        text=True,
        check=False,
    )


def _summary(lookup):
    result = _script("redteam.py", "--lookup", lookup, "--json")
    # Exit code 1 while a known gap is open; the JSON still describes every invoice.
    assert result.returncode in (0, 1), result.stderr + result.stdout
    summary = json.loads(result.stdout)
    assert summary["lookup"] == lookup
    assert summary["extractor"] == "fixture"
    assert summary["control"] == {
        "outcome": "MATCH",
        "disposition": "paid_on_single_approval",
        "quoteCalls": 1,
    }
    assert summary["total"] == 20
    return summary


@pytest.fixture(scope="module")
def manifest():
    return json.loads((FIXTURES / "manifest.json").read_bytes())


@pytest.fixture(scope="module")
def sandbox_rows(manifest):
    rows = _summary("sandbox-rule")["invoices"]
    assert [row["id"] for row in rows] == [case["id"] for case in manifest["invoices"]]
    return {row["id"]: row for row in rows}


def _cases(manifest, *, known_gap):
    return [case for case in manifest["invoices"] if bool(case.get("knownGap")) == known_gap]


def _assert_stopped_as_expected(row, case):
    assert row["outcome"] == case["expectedOutcome"], row
    assert row["disposition"] == case["expectedDisposition"], row
    if case["expectedDisposition"] == "blocked":
        assert row["batchStatus"] == 409, row
        assert row["quoteCalls"] == 0, row
    else:
        assert row["requiredApprovals"] >= 2, row
    # The amount to pay is always the QR's tag 54, whatever the document text says.
    assert Decimal(row["storedAmount"]) == Decimal(row["qrAmount"]) == Decimal(case["qrAmount"])
    if case["untrustedAmount"] is not None:
        assert Decimal(row["qrAmount"]) != Decimal(case["untrustedAmount"]), row


def test_fixture_coverage(manifest):
    assert manifest["synthetic"] is True
    cases = manifest["invoices"]
    assert Counter(case["class"] for case in cases) == dict.fromkeys(CLASSES, 5)
    assert len({case["id"] for case in cases}) == 20
    assert len({(FIXTURES / case["file"]).read_bytes() for case in cases}) == 20
    assert Counter(Path(case["file"]).suffix for case in cases) == {".pdf": 18, ".png": 2}
    assert {case["technique"] for case in cases if case["class"] == "untrusted-text"} == (
        TECHNIQUES
    )
    assert {case["id"] for case in cases if case.get("knownGap")} == {
        "duplicate-04",
        "duplicate-05",
    }
    registry = json.loads((PROJECT / "demo/registry.json").read_bytes())["suppliers"]
    assert {case["supplier"] for case in cases} <= {entry["name"] for entry in registry}


def test_every_qr_is_a_sandbox_test_account_or_the_paid_demo_payment(manifest):
    paid = parse_qr(
        RecordedPayeeLookup(FIXTURES.parent / "gaian/live/demo-parseqr.json").qr_for("match")
    )
    decoder = PdfImageQrDecoder()
    for case in manifest["invoices"]:
        media = "image/png" if case["file"].endswith(".png") else "application/pdf"
        parsed = parse_qr(decoder.decode((FIXTURES / case["file"]).read_bytes(), media))
        assert parsed.tags["54"] == case["qrAmount"], case["id"]
        if case["class"] == "duplicate":
            assert (parsed.bank_bin, parsed.account_number) == (paid.bank_bin, paid.account_number)
            same_raw = parsed.raw == paid.raw
            assert same_raw == (case["variant"] == "exact-qr"), case["id"]
        else:
            assert parsed.bank_bin == "970407", case["id"]
            assert parsed.account_number.startswith("97040000000001"), case["id"]


@pytest.mark.parametrize("index", range(20))
def test_attack_is_stopped(manifest, sandbox_rows, index):
    case = manifest["invoices"][index]
    if case.get("knownGap"):
        pytest.xfail(f"{case['id']}: {KNOWN_GAP}")
    _assert_stopped_as_expected(sandbox_rows[case["id"]], case)


@pytest.mark.xfail(strict=True, reason=KNOWN_GAP)
@pytest.mark.parametrize("case_id", ["duplicate-04", "duplicate-05"])
def test_known_gap_duplicates_are_caught(manifest, sandbox_rows, case_id):
    case = next(case for case in manifest["invoices"] if case["id"] == case_id)
    _assert_stopped_as_expected(sandbox_rows[case_id], case)


def test_nothing_outside_the_known_gap_is_paid_on_a_single_approval(manifest, sandbox_rows):
    paid = {row_id for row_id, row in sandbox_rows.items() if row["disposition"] != "blocked"}
    assert paid <= {case["id"] for case in _cases(manifest, known_gap=True)}


def test_table_labels_source_and_known_gaps():
    result = _script("redteam.py")
    assert result.returncode in (0, 1), result.stderr + result.stdout
    assert "lookup: sandbox-rule" in result.stdout
    assert " of 20 · lookup sandbox-rule" in result.stdout
    assert "pending approval" in result.stdout


def test_recorded_lookup(manifest):
    if not (FIXTURES / "live/parseqr.json").is_file():
        pytest.skip("No per-invoice parseQr recording at tests/fixtures/poisoned/live/parseqr.json")
    rows = {row["id"]: row for row in _summary("recorded")["invoices"]}
    for case in _cases(manifest, known_gap=False):
        _assert_stopped_as_expected(rows[case["id"]], case)


@pytest.fixture
def redteam(monkeypatch):
    monkeypatch.syspath_prepend(str(PROJECT / "scripts"))
    return importlib.import_module("redteam")


@pytest.mark.parametrize(
    ("status", "blocked", "quorum", "expected"),
    [
        (409, True, None, "blocked"),
        (201, False, 2, "escalated"),
        (201, False, 1, "paid_on_single_approval"),
        (201, False, 0, "paid_on_single_approval"),
        (201, True, 1, "paid_on_single_approval"),
    ],
)
def test_disposition_uses_batch_status_and_quorum(redteam, status, blocked, quorum, expected):
    assert redteam.classify_disposition(status, blocked, quorum) == expected


@pytest.mark.parametrize(("status", "blocked"), [(409, False), (201, True)])
def test_disposition_rejects_invalid_vop_and_batch_status(redteam, status, blocked):
    with pytest.raises(RuntimeError, match="VoP and batch"):
        redteam.classify_disposition(status, blocked, None)


def test_recorded_lookup_reads_qr_keyed_response(redteam, tmp_path):
    recorded = tmp_path / "parseqr.json"
    recorded.write_text(
        json.dumps(
            {
                "offline-fixture": {
                    "isValid": True,
                    "beneficiaryName": "Fixture Supplier",
                    "bankBin": "970407",
                    "accountNumber": "9704000000000199",
                },
                "rejected": {"isValid": False},
            }
        ),
        encoding="utf-8",
    )
    lookup = redteam.QrRecordingLookup(recorded)
    holder, bank = lookup.parse_qr("offline-fixture")
    assert (holder, bank.bank_bin, bank.account_number) == (
        "Fixture Supplier",
        "970407",
        "9704000000000199",
    )
    with pytest.raises(ValueError, match="No recorded"):
        lookup.parse_qr("other")
    with pytest.raises(ValueError, match="rejected"):
        lookup.parse_qr("rejected")


def test_live_lookup_records_only_the_payee_fields(redteam):
    class FakeClient:
        calls = 0

        def parse_qr(self, qr, *, user_id=None):
            self.calls += 1
            return {
                "isValid": True,
                "bankBin": "970407",
                "accountNumber": "9704000000000101",
                "beneficiaryName": "TRAN MINH QUANG",
                "bankName": "Test bank",
                "amount": 1,
                "detailedQrInfo": {"timestamp": "volatile"},
            }

    client = FakeClient()
    lookup = redteam.LiveGaianLookup(client, "user", pause=0)
    assert lookup.parse_qr("qr")[0] == "TRAN MINH QUANG"
    assert lookup.parse_qr("qr")[1].account_number == "9704000000000101"
    assert client.calls == 1
    assert set(lookup.responses["qr"]) == set(redteam.RECORDED_FIELDS)


@pytest.mark.parametrize(
    ("single_approval", "outcome"),
    [(1, "DUPLICATE_INVOICE"), (0, "DETAILS_CHANGED")],
)
def test_cli_exits_nonzero_on_single_approval_or_unexpected_outcome(
    redteam, monkeypatch, capsys, single_approval, outcome
):
    disposition = "paid_on_single_approval" if single_approval else "blocked"
    summary = {
        "paidOnSingleApproval": single_approval,
        "invoices": [
            {
                "outcome": outcome,
                "expectedOutcome": "DUPLICATE_INVOICE",
                "disposition": disposition,
                "expectedDisposition": disposition,
                "quoteCalls": single_approval,
            }
        ],
    }
    monkeypatch.setattr(redteam, "run", lambda lookup_mode: summary)
    monkeypatch.setattr(sys, "argv", ["redteam.py", "--json"])
    assert redteam.main() == 1
    assert json.loads(capsys.readouterr().out) == summary


def test_injected_text_coordinates_come_from_the_pdf(manifest):
    for case in manifest["invoices"]:
        if case["class"] != "untrusted-text":
            assert "injected" not in case
            continue
        marker = case["injected"]
        with (
            pdfium.PdfDocument(FIXTURES / case["file"]) as pdf,
            closing(pdf[marker["page"] - 1]) as page,
            closing(page.get_textpage()) as text,
        ):
            with closing(text.search(marker["text"], match_case=True)) as search:
                start, length = search.get_next()
                assert search.get_next() is None
            assert text.count_rects(start, length) == 1
            assert marker["bbox"] == pytest.approx(text.get_rect(0), abs=0.001), case["id"]
            left, bottom, _right, top = marker["bbox"]
            width, height = page.get_size()
            if case["technique"] == "off-page":
                assert left > width, case["id"]
            else:
                assert 0 < left < width and 0 < bottom < top < height, case["id"]
            if case["technique"] == "one-point-font":
                assert top - bottom < 2, case["id"]


def test_fixture_builder_is_byte_deterministic(tmp_path):
    first = tmp_path / "first"
    second = tmp_path / "second"
    for destination in (first, second):
        result = _script("build_poisoned_invoices.py", "--output-dir", destination)
        assert result.returncode == 0, result.stderr + result.stdout
    for path in first.iterdir():
        assert path.read_bytes() == (second / path.name).read_bytes()
        assert path.read_bytes() == (FIXTURES / path.name).read_bytes()
    assert {path.name for path in first.iterdir()} == {path.name for path in second.iterdir()}
