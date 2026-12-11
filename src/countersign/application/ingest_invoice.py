"""Read payment coordinates from the QR and verify the invoice supplier."""

from collections.abc import Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from hashlib import sha256

from countersign.application.ports import InvoiceFieldExtractor, InvoiceTextReader, QrDecoder
from countersign.application.verify_payee import VerifyPayee
from countersign.domain.invoice import ExtractedFields
from countersign.domain.invoice_text import TextSpan, find_payment_instructions
from countersign.domain.qr import ParsedQr, QrError, parse_qr
from countersign.domain.vop import VopResult
from countersign.domain.vop.engine import SeenInvoice


@dataclass(frozen=True, slots=True)
class IngestedInvoice:
    invoice_hash: str
    qr: ParsedQr
    fields: ExtractedFields
    vop: VopResult | None
    annotations: tuple[TextSpan, ...]


class IngestInvoice:
    def __init__(
        self,
        qr_decoder: QrDecoder,
        extractor: InvoiceFieldExtractor,
        verify_payee: VerifyPayee,
        *,
        text_reader: InvoiceTextReader,
    ) -> None:
        self._qr_decoder = qr_decoder
        self._extractor = extractor
        self._verify_payee = verify_payee
        self._text_reader = text_reader

    def __call__(
        self,
        document: bytes,
        media_type: str,
        *,
        manual_fields: ExtractedFields | None = None,
        seen_invoice_hashes: AbstractSet[str] = frozenset(),
        seen_invoices: Sequence[SeenInvoice] = (),
    ) -> IngestedInvoice:
        """Use manual fields when supplied. A missing supplier leaves VoP pending."""
        qr = parse_qr(self._qr_decoder.decode(document, media_type))
        if (qr.format, qr.country, qr.currency_alpha) != ("vietqr", "VN", "VND"):
            raise QrError("A Vietnamese VietQR in VND is required")
        if qr.amount is None:
            raise QrError("The VietQR must include the payment amount (tag 54)")

        fields = manual_fields
        if fields is None:
            fields = self._extractor.extract(document, media_type) or ExtractedFields()

        vop = None
        supplier = fields.supplier_name
        if supplier is not None and supplier.value.strip():
            _, vop = self._verify_payee(
                qr.raw,
                supplier.value,
                seen_invoice_hashes=seen_invoice_hashes,
                seen_invoices=seen_invoices,
            )

        annotations = find_payment_instructions(self._text_reader.read(document, media_type))
        return IngestedInvoice(sha256(qr.raw.encode()).hexdigest(), qr, fields, vop, annotations)
