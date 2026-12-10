"""Read QR payloads from invoice PDFs and photos."""

from contextlib import closing
from threading import Lock

import cv2
import numpy as np
import pypdfium2 as pdfium

# PDFium calls from separate threads must not overlap, even for different documents.
_PDFIUM_LOCK = Lock()


class QrNotFound(ValueError):
    """The invoice contains no readable QR."""


class AmbiguousQr(ValueError):
    """The invoice contains more than one distinct QR payload."""


class UnreadableQr(ValueError):
    """A detected QR cannot be decoded and compared with other codes."""


class PdfImageQrDecoder:
    def decode(self, document: bytes, media_type: str) -> str:
        detector = cv2.QRCodeDetector()
        if media_type == "application/pdf":
            payloads = _pdf_payloads(document, detector)
        elif media_type in {"image/png", "image/jpeg"}:
            payloads = _image_payloads(document, detector)
        else:
            raise ValueError("Upload an invoice as PDF, PNG or JPEG")

        if not payloads:
            raise QrNotFound("No QR code could be read from the invoice")
        if len(payloads) > 1:
            raise AmbiguousQr("The invoice contains different QR codes. Use one payment QR.")
        return payloads.pop()


def _read_payloads(detector: cv2.QRCodeDetector, pixels: np.ndarray) -> set[str]:
    try:
        _, decoded, points, _ = detector.detectAndDecodeMulti(pixels)
    except UnicodeDecodeError:
        raise UnreadableQr("QR payload must be valid UTF-8") from None

    payloads = {payload for payload in decoded if payload}
    if len(payloads) < 2 and points is not None and (len(decoded) < len(points) or "" in decoded):
        raise UnreadableQr("A detected QR code is unreadable. Upload a clearer copy.")
    return payloads


def _image_payloads(document: bytes, detector: cv2.QRCodeDetector) -> set[str]:
    try:
        image = cv2.imdecode(np.frombuffer(document, dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
    except cv2.error:
        raise ValueError("Invalid image invoice") from None
    if image is None:
        raise ValueError("Invalid image invoice")
    return _read_payloads(detector, image)


def _pdf_payloads(document: bytes, detector: cv2.QRCodeDetector) -> set[str]:
    payloads: set[str] = set()
    try:
        with _PDFIUM_LOCK, pdfium.PdfDocument(document) as pdf:
            for page in pdf:
                with closing(page), closing(page.render(scale=2, grayscale=True)) as bitmap:
                    payloads.update(_read_payloads(detector, bitmap.to_numpy()))
                if len(payloads) > 1:
                    break
    except pdfium.PdfiumError:
        raise ValueError("Invalid PDF invoice or PDF could not be rendered") from None
    return payloads
