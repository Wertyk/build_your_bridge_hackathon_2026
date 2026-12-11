from decimal import Decimal, localcontext

import pytest

from countersign.domain.qr import generate_vietqr, parse_qr
from countersign.domain.vop import BankDetails, Supplier, VopOutcome, engine, verify_payee

DETAILS = BankDetails(bank_bin="990001", account_number="0000000101")
SUPPLIER = Supplier(name="Taven Co., Ltd.", accounts=(DETAILS,))


@pytest.mark.parametrize(
    ("invoice_name", "bank_name", "outcome", "registered_bank_name"),
    [
        ("Taven Co., Ltd.", "TRAN MINH QUANG", VopOutcome.DETAILS_CHANGED, "Tran Minh Quang"),
        ("Unknown vendor", "TRAN MINH QUANG", VopOutcome.NO_MATCH, "Tran Minh Quang"),
        ("Tran Minh", "TRAN MINH QUANG", VopOutcome.NEW_PAYEE, "Tran Minh Quang"),
        ("Tran Minh Quang", "TRAN MINH QUANG", VopOutcome.MATCH, None),
        ("Taven Co., Ltd.", "A different name", VopOutcome.DETAILS_CHANGED, None),
    ],
)
def test_bank_name_supplier_uses_an_exact_normalized_registry_match(
    invoice_name, bank_name, outcome, registered_bank_name
):
    account = BankDetails("990001", "0000000102")
    result = verify_payee(
        invoice_name=invoice_name,
        bank_name=bank_name,
        bank_details=account,
        suppliers=iter((SUPPLIER, Supplier("Tran Minh Quang", (account,)))),
        invoice_hash="invoice-003",
    )
    assert result.outcome == outcome
    assert result.bank_name_supplier == registered_bank_name

    assert result.bank_name_supplier_account_on_file is (
        None if bank_name == "A different name" else True
    )


@pytest.mark.parametrize("duplicate", [False, True])
def test_bank_named_supplier_account_check_is_separate_from_invoice_and_duplicate(duplicate):
    account = BankDetails("990001", "0000000102")
    result = verify_payee(
        invoice_name=SUPPLIER.name,
        bank_name="BANK SUPPLY",
        bank_details=account,
        suppliers=(SUPPLIER, Supplier("Bank Supply", (DETAILS,))),
        invoice_hash="invoice",
        seen_invoice_hashes={"invoice"} if duplicate else set(),
    )
    assert result.outcome is (
        VopOutcome.DUPLICATE_INVOICE if duplicate else VopOutcome.DETAILS_CHANGED
    )
    assert result.bank_name_supplier == "Bank Supply"
    assert result.bank_name_supplier_account_on_file is False


def test_payment_keys_canonicalize_amount_and_purpose_without_rounding():
    def keys(**overrides):
        fields = {
            "bank_bin": DETAILS.bank_bin,
            "account_number": DETAILS.account_number,
            "amount": Decimal("123.456"),
            "purpose": "Invoice 001",
        }
        return engine.payment_keys(parse_qr(generate_vietqr(**(fields | overrides))))

    original = keys()
    assert original is not None
    with localcontext(prec=3):
        assert keys(amount=Decimal("123.45600"), purpose=" invoice  001 ") == original
        assert keys(amount=Decimal("123.457")) != original
    different_purpose = keys(purpose="Invoice 002")
    assert different_purpose.payment_identity != original.payment_identity
    assert different_purpose.payee_amount_identity == original.payee_amount_identity
    for changed in (keys(currency_numeric="608"), keys(account_number="101")):
        assert changed.payee_amount_identity != original.payee_amount_identity
    assert keys(amount=None) is None


@pytest.mark.parametrize(
    ("similarity", "outcome", "approvals", "blocked"),
    [
        (79.99, VopOutcome.NO_MATCH, 0, True),
        (80, VopOutcome.CLOSE, 2, False),
        (91.99, VopOutcome.CLOSE, 2, False),
        (92, VopOutcome.MATCH, 1, False),
    ],
)
def test_thresholds_use_unrounded_similarity(monkeypatch, similarity, outcome, approvals, blocked):
    def score(registered_name, bank_name):
        assert (registered_name, bank_name) == ("TAVEN", "TAVON")
        return similarity

    monkeypatch.setattr(engine, "token_set_ratio", score)

    result = verify_payee(
        invoice_name="Taven INC.",
        bank_name="Tavon Corp.",
        bank_details=DETAILS,
        suppliers=(SUPPLIER,),
        invoice_hash="invoice-001",
        seen_invoice_hashes=set(),
    )

    assert (result.outcome, result.required_approvals, result.blocked) == (
        outcome,
        approvals,
        blocked,
    )
    assert result.similarity == similarity


@pytest.mark.parametrize(
    ("similarity", "outcome", "approvals", "blocked"),
    [
        (79.99, VopOutcome.NO_MATCH, 0, True),
        (80, VopOutcome.NEW_PAYEE, 2, False),
        (100, VopOutcome.NEW_PAYEE, 2, False),
    ],
)
def test_unknown_payee_uses_close_threshold(monkeypatch, similarity, outcome, approvals, blocked):
    def score(invoice_name, bank_name):
        assert (invoice_name, bank_name) == ("TAVON", "TAVEN")
        return similarity

    monkeypatch.setattr(engine, "token_set_ratio", score)

    result = verify_payee(
        invoice_name="Tavon LLC",
        bank_name="Taven Corp.",
        bank_details=DETAILS,
        suppliers=(SUPPLIER,),
        invoice_hash="invoice-001",
        seen_invoice_hashes=set(),
    )

    assert (result.outcome, result.required_approvals, result.blocked) == (
        outcome,
        approvals,
        blocked,
    )
    assert result.similarity == similarity
    assert result.registered_accounts == ()


@pytest.mark.parametrize(
    ("invoice_name", "bank_name"),
    [
        ("", "Tavon"),
        ("Công ty TNHH", "Tavon"),
        ("Tavon", None),
        ("Tavon", ""),
        ("Tavon", " \t"),
        ("Tavon", "Corp. Ltd."),
        ("", None),
    ],
)
def test_unknown_payee_requires_both_names(invoice_name, bank_name):
    result = verify_payee(
        invoice_name=invoice_name,
        bank_name=bank_name,
        bank_details=DETAILS,
        suppliers=(SUPPLIER,),
        invoice_hash="invoice-001",
        seen_invoice_hashes=set(),
    )

    assert result.outcome is VopOutcome.NO_MATCH
    assert result.required_approvals == 0
    assert result.blocked is True
    assert result.similarity is None


@pytest.mark.parametrize(
    ("suppliers", "bank_details", "seen", "outcome", "approvals", "blocked"),
    [
        ((), DETAILS, True, VopOutcome.DUPLICATE_INVOICE, 0, True),
        ((SUPPLIER,), DETAILS, True, VopOutcome.DUPLICATE_INVOICE, 0, True),
        (
            (SUPPLIER,),
            BankDetails(bank_bin="990002", account_number=DETAILS.account_number),
            True,
            VopOutcome.DUPLICATE_INVOICE,
            0,
            True,
        ),
        (
            (SUPPLIER,),
            BankDetails(bank_bin="990002", account_number=DETAILS.account_number),
            False,
            VopOutcome.DETAILS_CHANGED,
            0,
            True,
        ),
    ],
)
def test_preconditions_take_precedence_over_name_comparison(
    monkeypatch, suppliers, bank_details, seen, outcome, approvals, blocked
):
    def unexpected_score(*args):
        pytest.fail("Name scoring ran before checking the invoice and registry")

    monkeypatch.setattr(engine, "token_set_ratio", unexpected_score)

    result = verify_payee(
        invoice_name="Taven",
        bank_name="Zoruma",
        bank_details=bank_details,
        suppliers=suppliers,
        invoice_hash="invoice-001",
        seen_invoice_hashes={"invoice-001"} if seen else set(),
    )

    assert (result.outcome, result.required_approvals, result.blocked) == (
        outcome,
        approvals,
        blocked,
    )
    assert result.similarity is None
    assert result.name_diff.bank
    if seen:
        assert result.registered_accounts == ()


def test_account_details_must_match_one_registered_pair():
    second_account = BankDetails(bank_bin="990002", account_number="0000000202")
    third_account = BankDetails(bank_bin="990003", account_number="0000000303")
    supplier = Supplier(name=SUPPLIER.name, accounts=(DETAILS, second_account))
    mixed_details = BankDetails(
        bank_bin=DETAILS.bank_bin, account_number=second_account.account_number
    )
    invoice = {
        "invoice_name": "Taven",
        "bank_name": "Taven",
        "suppliers": (
            supplier,
            Supplier("Other supplier", (mixed_details,)),
            Supplier("Távén Inc.", (third_account,)),
        ),
        "invoice_hash": "invoice-002",
        "seen_invoice_hashes": set(),
    }

    match = verify_payee(bank_details=second_account, **invoice)
    assert match.outcome is VopOutcome.MATCH
    assert match.registered_accounts == (DETAILS, second_account, third_account)

    changed = verify_payee(bank_details=mixed_details, **invoice)
    assert changed.outcome is VopOutcome.DETAILS_CHANGED
    assert changed.registered_accounts == (DETAILS, second_account, third_account)


@pytest.mark.parametrize("bank_name", [None, " ", "Corp. Ltd."])
def test_missing_bank_name_cannot_match_known_supplier(bank_name):
    result = verify_payee(
        invoice_name="Taven",
        bank_name=bank_name,
        bank_details=DETAILS,
        suppliers=(SUPPLIER,),
        invoice_hash="invoice-001",
        seen_invoice_hashes=set(),
    )

    assert result.outcome is VopOutcome.NO_MATCH
    assert result.required_approvals == 0
    assert result.blocked is True
    assert result.bank_name == bank_name
    assert result.name_diff.bank == ()


def test_normalized_name_diff_keeps_characters_for_both_sides():
    invoice_name = "Công ty TNHH Ábxcdef"
    bank_name = "Yàbczef, Inc."

    result = verify_payee(
        invoice_name=invoice_name,
        bank_name=bank_name,
        bank_details=DETAILS,
        suppliers=(),
        invoice_hash="invoice-003",
        seen_invoice_hashes=set(),
    )

    assert result.invoice_name == invoice_name
    assert result.bank_name == bank_name
    assert result.bank_details == DETAILS
    assert [(segment.kind, segment.text) for segment in result.name_diff.invoice] == [
        ("equal", "AB"),
        ("delete", "X"),
        ("equal", "C"),
        ("replace", "D"),
        ("equal", "EF"),
    ]
    assert [(segment.kind, segment.text) for segment in result.name_diff.bank] == [
        ("insert", "Y"),
        ("equal", "AB"),
        ("equal", "C"),
        ("replace", "Z"),
        ("equal", "EF"),
    ]
