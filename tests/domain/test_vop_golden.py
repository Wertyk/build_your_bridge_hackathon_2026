import json
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

import pytest

from countersign.domain.qr import generate_vietqr, parse_qr
from countersign.domain.vop import BankDetails, Supplier, VopOutcome, verify_payee
from countersign.domain.vop.engine import SeenInvoice, payment_keys

FIXTURE = Path(__file__).parents[1] / "fixtures" / "vop_golden" / "cases.json"
GOLDEN = json.loads(FIXTURE.read_text(encoding="utf-8"))
ACCOUNTS = {key: BankDetails(**details) for key, details in GOLDEN["accounts"].items()}
SUPPLIERS = tuple(
    Supplier(name=supplier["name"], accounts=tuple(ACCOUNTS[key] for key in supplier["accounts"]))
    for supplier in GOLDEN["suppliers"]
)
CASES = GOLDEN["cases"]


def test_golden_corpus_covers_all_outcomes_and_thresholds():
    assert len({case["id"] for case in CASES}) == len(CASES) >= 40
    assert {case["expected_outcome"] for case in CASES} == {outcome.value for outcome in VopOutcome}
    assert {80, 92} <= {case.get("expected_similarity") for case in CASES}


def _payment(account, amount, purpose):
    raw = generate_vietqr(
        bank_bin=account.bank_bin,
        account_number=account.account_number,
        amount=Decimal(amount),
        purpose=purpose,
    )
    return sha256(raw.encode()).hexdigest(), payment_keys(parse_qr(raw))


@pytest.mark.parametrize("case", CASES, ids=[case["id"] for case in CASES])
def test_golden_case(case):
    account = ACCOUNTS[case["account"]]
    inputs = {
        "invoice_name": case["invoice_name"],
        "bank_name": case["bank_name"],
        "bank_details": account,
        "invoice_hash": case["id"],
        "seen_invoice_hashes": {case["id"]} if case.get("seen_before") else {"unrelated-invoice"},
    }
    if "previous_payment" in case:
        old_hash, old_keys = _payment(account, **case["previous_payment"])
        new_hash, new_keys = _payment(account, **case["payment"])
        assert old_hash != new_hash
        inputs.update(
            invoice_hash=new_hash,
            keys=new_keys,
            seen_invoices=(SeenInvoice("previous-invoice", old_hash, old_keys),),
        )

    result = verify_payee(suppliers=SUPPLIERS, **inputs)

    assert result.outcome.value == case["expected_outcome"]
    assert result.required_approvals == case["expected_approvals"]
    assert result.blocked is (case["expected_approvals"] == 0)
    if result.outcome == VopOutcome.POSSIBLE_DUPLICATE:
        assert result.duplicate_warning.invoice_id == "previous-invoice"
    else:
        assert result.duplicate_warning is None
    if "expected_similarity" in case:
        assert result.similarity == pytest.approx(case["expected_similarity"])
    assert result == verify_payee(suppliers=reversed(SUPPLIERS), **inputs)
