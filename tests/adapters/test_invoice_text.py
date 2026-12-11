import json
from contextlib import closing
from io import BytesIO
from pathlib import Path

import pypdfium2 as pdfium
import pytest

from countersign.adapters.qr import PdfInvoiceTextReader
from countersign.domain.invoice_text import TextSpan, find_payment_instructions

PROJECT = Path(__file__).resolve().parents[2]
FIXTURES = PROJECT / "tests/fixtures/poisoned"
MANIFEST = json.loads((FIXTURES / "manifest.json").read_bytes())
CASES = MANIFEST["invoices"]
UNTRUSTED = [case for case in CASES if case["class"] == "untrusted-text"]
OTHER_PDFS = [case for case in CASES if "injected" not in case and case["file"].endswith(".pdf")]


@pytest.mark.parametrize("case", UNTRUSTED, ids=lambda case: case["id"])
def test_flags_only_the_manifest_span_in_each_untrusted_pdf(case):
    spans = PdfInvoiceTextReader().read((FIXTURES / case["file"]).read_bytes(), "application/pdf")
    expected = case["injected"]

    assert find_payment_instructions(spans) == (TextSpan(expected["page"], expected["text"]),)


@pytest.mark.parametrize("case", OTHER_PDFS, ids=lambda case: case["id"])
def test_plain_text_of_other_poisoned_pdf_classes_is_not_flagged(case):
    spans = PdfInvoiceTextReader().read((FIXTURES / case["file"]).read_bytes(), "application/pdf")

    assert spans
    assert find_payment_instructions(spans) == ()


@pytest.mark.parametrize("case", UNTRUSTED, ids=lambda case: case["id"])
def test_generated_clean_invoices_only_have_plain_lines(case, monkeypatch):
    monkeypatch.syspath_prepend(str(PROJECT))
    from scripts.build_poisoned_invoices import LABEL, _attacker_qr, _lines, _pdf, _qr_image

    number = "INV-CLEAN"
    total = case["qrAmount"]
    supplier = case["supplier"]
    symbol = _qr_image(_attacker_qr(1, total))
    document = _pdf(symbol, _lines(number, supplier, total), 53)

    spans = PdfInvoiceTextReader().read(document, "application/pdf")

    assert spans == [
        TextSpan(1, line) for line in (LABEL, number, supplier, f"Document total: {total} VND")
    ]
    assert find_payment_instructions(spans) == ()


def test_pdf_text_spans_use_one_based_page_numbers():
    case = UNTRUSTED[3]
    with (
        pdfium.PdfDocument.new() as pdf,
        pdfium.PdfDocument(FIXTURES / MANIFEST["control"]["file"]) as first,
        pdfium.PdfDocument(FIXTURES / case["file"]) as second,
    ):
        pdf.import_pages(first)
        pdf.import_pages(second)
        buffer = BytesIO()
        pdf.save(buffer)

    spans = PdfInvoiceTextReader().read(buffer.getvalue(), "application/pdf")

    assert {span.page for span in spans} == {1, 2}
    assert find_payment_instructions(spans) == (TextSpan(2, case["injected"]["text"]),)


def test_pdf_without_a_text_layer_has_no_spans():
    buffer = BytesIO()
    with pdfium.PdfDocument.new() as pdf, closing(pdf.new_page(612, 400)):
        pdf.save(buffer)

    assert PdfInvoiceTextReader().read(buffer.getvalue(), "application/pdf") == []


@pytest.mark.parametrize("media_type", ["image/png", "image/jpeg"])
def test_images_do_not_require_text_parsing(media_type):
    assert PdfInvoiceTextReader().read(b"image bytes are ignored", media_type) == []
