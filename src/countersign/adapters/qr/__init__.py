"""Read QR payloads and PDF text from invoice uploads."""

from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass, field
from threading import Lock
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import cv2
    import numpy as np

from countersign.domain.invoice_text import TextSpan

# PDFium calls from separate threads must not overlap, even for different documents.
_PDFIUM_LOCK = Lock()


class QrNotFound(ValueError):
    """The invoice contains no readable QR."""


class AmbiguousQr(ValueError):
    """The invoice contains more than one distinct QR payload."""


class UnreadableQr(ValueError):
    """A detected QR cannot be decoded and compared with other codes."""


type _Detectors = tuple[cv2.QRCodeDetectorAruco, cv2.QRCodeDetector]


@dataclass
class _QrScan:
    payloads: set[str] = field(default_factory=set)
    readable_areas: list[np.ndarray] = field(default_factory=list)
    unreadable_areas: list[np.ndarray] = field(default_factory=list)
    invalid_utf8: bool = False

    def add(self, decoded: tuple[str, ...], points: np.ndarray | None, scale: int) -> None:
        import cv2

        self.payloads.update(payload for payload in decoded if payload)
        if points is None:
            return
        for index, corners in enumerate(points.reshape(-1, 4, 2)):
            area = cv2.convexHull(corners / scale)
            if index < len(decoded) and decoded[index]:
                self.readable_areas.append(area)
            else:
                self.unreadable_areas.append(area)

    def unreadable_reason(self) -> str | None:
        if self.invalid_utf8:
            return "QR payload must be valid UTF-8"
        for area in self.unreadable_areas:
            if not any(_same_qr_area(area, readable) for readable in self.readable_areas):
                return "A detected QR code is unreadable. Upload a clearer copy."
        return None


def _same_qr_area(first: np.ndarray, second: np.ndarray) -> bool:
    import cv2

    # Detectors can report slightly different corners for the same symbol.
    intersection, _ = cv2.intersectConvexConvex(first, second)
    union = cv2.contourArea(first) + cv2.contourArea(second) - intersection
    return intersection > 0.6 * union


class PdfImageQrDecoder:
    def decode(self, document: bytes, media_type: str) -> str:
        import cv2

        detectors = cv2.QRCodeDetectorAruco(), cv2.QRCodeDetector()
        if media_type == "application/pdf":
            payloads, unreadable = _pdf_payloads(document, detectors)
        elif media_type in {"image/png", "image/jpeg"}:
            payloads, unreadable = _image_payloads(document, detectors)
        else:
            raise ValueError("Upload an invoice as PDF, PNG or JPEG")

        if len(payloads) > 1:
            raise AmbiguousQr("The invoice contains different QR codes. Use one payment QR.")
        if unreadable:
            raise UnreadableQr(unreadable)
        if not payloads:
            raise QrNotFound("No QR code could be read from the invoice")
        return payloads.pop()


class PdfInvoiceTextReader:
    def read(self, document: bytes, content_type: str) -> list[TextSpan]:
        if content_type != "application/pdf":
            return []

        import pypdfium2 as pdfium

        spans = []
        try:
            with _PDFIUM_LOCK, pdfium.PdfDocument(document) as pdf:
                for number, page in enumerate(pdf, 1):
                    with closing(page), closing(page.get_textpage()) as text:
                        # The full character range includes text outside the visible page.
                        lines = text.get_text_range(count=text.count_chars()).splitlines()
                        spans.extend(TextSpan(number, line) for line in lines if line.strip())
        except pdfium.PdfiumError:
            raise ValueError("Invalid PDF invoice or PDF text could not be read") from None
        return spans


def _read_payloads(
    detectors: _Detectors, pixels: np.ndarray, scan: _QrScan, scale: int = 1
) -> None:
    aruco, standard = detectors
    for detector in (aruco, standard):
        try:
            _, decoded, points, _ = detector.detectAndDecodeMulti(pixels)
        except UnicodeDecodeError:
            scan.invalid_utf8 = True
        else:
            scan.add(decoded, points, scale)

    try:
        payload, points, _ = standard.detectAndDecode(pixels)
    except UnicodeDecodeError:
        scan.invalid_utf8 = True
    else:
        scan.add((payload,), points, scale)


def _image_payloads(document: bytes, detectors: _Detectors) -> tuple[set[str], str | None]:
    import cv2
    import numpy as np

    try:
        image = cv2.imdecode(np.frombuffer(document, dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
    except cv2.error:
        raise ValueError("Invalid image invoice") from None
    if image is None:
        raise ValueError("Invalid image invoice")
    scan = _QrScan()
    _read_payloads(detectors, image, scan)
    return scan.payloads, scan.unreadable_reason()


def _pdf_payloads(document: bytes, detectors: _Detectors) -> tuple[set[str], str | None]:
    import pypdfium2 as pdfium

    payloads: set[str] = set()
    unreadable = None
    try:
        with _PDFIUM_LOCK, pdfium.PdfDocument(document) as pdf:
            for page in pdf:
                scan = _QrScan()
                with closing(page):
                    for scale in (2, 3):
                        with closing(page.render(scale=scale, grayscale=True)) as bitmap:
                            _read_payloads(detectors, bitmap.to_numpy(), scan, scale)
                        if scan.payloads:
                            break
                payloads.update(scan.payloads)
                if len(payloads) > 1:
                    break
                unreadable = unreadable or scan.unreadable_reason()
    except pdfium.PdfiumError:
        raise ValueError("Invalid PDF invoice or PDF could not be rendered") from None
    return payloads, unreadable
