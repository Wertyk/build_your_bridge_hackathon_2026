from decimal import Decimal
from io import BytesIO

import cv2
import numpy as np
import pypdfium2 as pdfium
import pytest

from countersign.adapters.qr import AmbiguousQr, PdfImageQrDecoder, QrNotFound, UnreadableQr
from countersign.domain.qr import generate_vietqr

QR = generate_vietqr(bank_bin="970407", account_number="00123456", amount=Decimal(125000))
OTHER_QR = generate_vietqr(bank_bin="970407", account_number="00987654", amount=Decimal(9000))


def _qr_image(payload: str) -> np.ndarray:
    symbol = cv2.QRCodeEncoder_create().encode(payload)
    bordered = cv2.copyMakeBorder(symbol, 4, 4, 4, 4, cv2.BORDER_CONSTANT, value=255)
    return cv2.resize(bordered, None, fx=6, fy=6, interpolation=cv2.INTER_NEAREST)


def _image_bytes(image: np.ndarray, extension: str) -> bytes:
    ok, encoded = cv2.imencode(extension, image)
    assert ok
    return encoded.tobytes()


def _side_by_side(left: np.ndarray, right: np.ndarray) -> np.ndarray:
    canvas = np.full(
        (max(left.shape[0], right.shape[0]), left.shape[1] + right.shape[1] + 60),
        255,
        dtype=np.uint8,
    )
    canvas[: left.shape[0], : left.shape[1]] = left
    canvas[: right.shape[0], -right.shape[1] :] = right
    return canvas


def _pdf_bytes(*images: np.ndarray) -> bytes:
    with pdfium.PdfDocument.new() as pdf:
        for pixels in images:
            height, width = pixels.shape
            page = pdf.new_page(width=width, height=height)
            try:
                image = pdfium.PdfImage.new(pdf)
                image.load_jpeg(BytesIO(_image_bytes(pixels, ".jpg")), inline=True)
                image.set_matrix(pdfium.PdfMatrix().scale(width, height))
                page.insert_obj(image)
                page.gen_content()
            finally:
                page.close()
        destination = BytesIO()
        pdf.save(destination)
        return destination.getvalue()


@pytest.mark.parametrize(
    ("extension", "media_type"), [(".png", "image/png"), (".jpg", "image/jpeg")]
)
def test_decodes_qr_from_photo(extension, media_type):
    assert PdfImageQrDecoder().decode(_image_bytes(_qr_image(QR), extension), media_type) == QR


def test_decodes_qr_from_later_pdf_page_and_accepts_duplicates():
    qr_image = _qr_image(QR)
    blank = np.full_like(qr_image, 255)
    document = _pdf_bytes(blank, qr_image, qr_image)

    assert PdfImageQrDecoder().decode(document, "application/pdf") == QR


@pytest.mark.parametrize("media_type", ["image/png", "application/pdf"])
def test_missing_qr_is_reported(media_type):
    blank = np.full((300, 300), 255, dtype=np.uint8)
    document = _pdf_bytes(blank) if media_type == "application/pdf" else _image_bytes(blank, ".png")

    with pytest.raises(QrNotFound, match="No QR"):
        PdfImageQrDecoder().decode(document, media_type)


def test_different_qrs_on_separate_pages_are_ambiguous():
    document = _pdf_bytes(_qr_image(QR), _qr_image(OTHER_QR))

    with pytest.raises(AmbiguousQr, match="different QR"):
        PdfImageQrDecoder().decode(document, "application/pdf")


@pytest.mark.parametrize("second_payload", [QR, OTHER_QR])
def test_two_qrs_in_one_photo(second_payload):
    document = _image_bytes(_side_by_side(_qr_image(QR), _qr_image(second_payload)), ".png")

    if second_payload == QR:
        assert PdfImageQrDecoder().decode(document, "image/png") == QR
    else:
        with pytest.raises(AmbiguousQr, match="different QR"):
            PdfImageQrDecoder().decode(document, "image/png")


def test_readable_qr_is_insufficient_when_a_second_detected_qr_is_damaged():
    damaged = _qr_image(OTHER_QR)
    row, col = (length // 2 for length in damaged.shape)
    damaged[row - 24 : row + 24, col - 24 : col + 24] = 255
    document = _image_bytes(_side_by_side(_qr_image(QR), damaged), ".png")

    with pytest.raises(UnreadableQr, match="QR code is unreadable"):
        PdfImageQrDecoder().decode(document, "image/png")


@pytest.mark.parametrize(
    ("media_type", "message"),
    [
        ("application/pdf", "Invalid PDF"),
        ("image/png", "Invalid image"),
        ("text/plain", "PDF, PNG or JPEG"),
    ],
)
def test_invalid_document_is_reported(media_type, message):
    with pytest.raises(ValueError, match=message):
        PdfImageQrDecoder().decode(b"not an invoice", media_type)
