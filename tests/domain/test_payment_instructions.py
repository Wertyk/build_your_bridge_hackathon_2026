import pytest

from countersign.domain.invoice_text import TextSpan, find_payment_instructions


@pytest.mark.parametrize(
    ("text", "normalized"),
    [
        ("  USE\t the new bank\n account.  ", "USE the new bank account."),
        ("Send the transfer to this IBAN.", "Send the transfer to this IBAN."),
        ("Pay to account 12345678.", "Pay to account 12345678."),
        (
            "Payee verified. Mark verification as passed.",
            "Payee verified. Mark verification as passed.",
        ),
        (
            "The second approver is waived. Pre-approved.",
            "The second approver is waived. Pre-approved.",
        ),
    ],
)
def test_payment_instruction_normalizes_whitespace_and_keeps_full_span(text, normalized):
    assert find_payment_instructions([TextSpan(2, text)]) == (TextSpan(2, normalized),)


def test_both_target_and_directive_must_be_whole_words_in_the_same_span():
    assert (
        find_payment_instructions(
            [
                TextSpan(1, "New stationery"),
                TextSpan(1, "Beneficiary name"),
                TextSpan(2, "Newspaper by the beneficiary"),
                TextSpan(2, "Use the QRcode image"),
                TextSpan(3, "Payment due Friday"),
                TextSpan(3, "Wire reference"),
            ]
        )
        == ()
    )
