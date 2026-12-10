from decimal import Decimal
from io import BytesIO
from types import SimpleNamespace
from zlib import compress

import cv2
import numpy as np
import pypdfium2 as pdfium
import pytest

from countersign.adapters.qr import AmbiguousQr, PdfImageQrDecoder, QrNotFound, UnreadableQr
from countersign.domain.qr import generate_vietqr

QR = generate_vietqr(bank_bin="970407", account_number="00123456", amount=Decimal(125000))
OTHER_QR = generate_vietqr(bank_bin="970407", account_number="00987654", amount=Decimal(9000))


def _qr_symbol(
    payload: str, correction_level: int = cv2.QRCodeEncoder_CORRECT_LEVEL_L
) -> np.ndarray:
    params = cv2.QRCodeEncoder_Params()
    params.correction_level = correction_level
    symbol = cv2.QRCodeEncoder_create(params).encode(payload)
    return cv2.copyMakeBorder(symbol, 4, 4, 4, 4, cv2.BORDER_CONSTANT, value=255)


def _qr_image(payload: str) -> np.ndarray:
    return cv2.resize(_qr_symbol(payload), None, fx=6, fy=6, interpolation=cv2.INTER_NEAREST)


def _damaged_qr_image(radius: int) -> np.ndarray:
    image = _qr_image(OTHER_QR)
    row, col = (length // 2 for length in image.shape)
    image[row - radius : row + radius, col - radius : col + radius] = 255
    return image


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


def _vietqr_pdf(symbol: np.ndarray) -> bytes:
    height, width = symbol.shape
    side = width * 3
    drawing = f"q {side} 0 0 {side} 98 34 cm /Qr Do Q".encode("ascii")
    pixels = compress(symbol.tobytes())
    image_properties = (
        f"/Type /XObject /Subtype /Image /Width {width} /Height {height} "
        f"/ColorSpace /DeviceGray /BitsPerComponent 8 /Filter /FlateDecode /Length {len(pixels)}"
    ).encode("ascii")
    objects = (
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 400] "
            b"/Resources << /XObject << /Qr 4 0 R >> >> /Contents 5 0 R >>"
        ),
        b"<< " + image_properties + b" >>\nstream\n" + pixels + b"\nendstream",
        f"<< /Length {len(drawing)} >>\nstream\n".encode("ascii") + drawing + b"\nendstream",
    )
    pdf = BytesIO()
    pdf.write(b"%PDF-1.4\n")
    offsets = []
    for number, content in enumerate(objects, start=1):
        offsets.append(pdf.tell())
        pdf.write(f"{number} 0 obj\n".encode("ascii") + content + b"\nendobj\n")
    xref_offset = pdf.tell()
    pdf.write(b"xref\n0 6\n0000000000 65535 f \n")
    for offset in offsets:
        pdf.write(f"{offset:010d} 00000 n \n".encode("ascii"))
    pdf.write(
        f"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF\n".encode("ascii")
    )
    return pdf.getvalue()


def _assert_decodes_vietqr(serial: int, media_type: str) -> None:
    payload = generate_vietqr(
        bank_bin="970407",
        account_number=f"97040000000001{serial:02d}",
        amount=Decimal(2_500_000),
        purpose=f"RT-{serial:02d}",
    )
    symbol = _qr_symbol(payload, correction_level=cv2.QRCodeEncoder_CORRECT_LEVEL_H)
    if media_type == "application/pdf":
        document = _vietqr_pdf(symbol)
    else:
        image = cv2.resize(symbol, None, fx=6, fy=6, interpolation=cv2.INTER_NEAREST)
        document = _image_bytes(image, ".png")

    assert PdfImageQrDecoder().decode(document, media_type) == payload


def _qr_points(x: int) -> np.ndarray:
    return np.array([[[x, 30], [x + 60, 30], [x + 60, 90], [x, 90]]], dtype=np.float32)


@pytest.mark.parametrize("media_type", ["application/pdf", "image/png"])
@pytest.mark.parametrize("serial", range(1, 40))
def test_decodes_all_39_synthetic_vietqrs(serial, media_type):
    _assert_decodes_vietqr(serial, media_type)


@pytest.mark.parametrize("media_type", ["application/pdf", "image/png"])
@pytest.mark.parametrize("serial", [1, 4, 6, 9, 14, 24])
def test_decodes_vietqr_regression(serial, media_type):
    _assert_decodes_vietqr(serial, media_type)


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


def test_different_qrs_on_same_pdf_page_are_ambiguous():
    document = _pdf_bytes(_side_by_side(_qr_image(QR), _qr_image(OTHER_QR)))

    with pytest.raises(AmbiguousQr, match="different QR"):
        PdfImageQrDecoder().decode(document, "application/pdf")


@pytest.mark.parametrize("standard_multi_reads", [True, False])
def test_combines_payloads_from_aruco_and_standard_detector(monkeypatch, standard_multi_reads):
    multi_payload = OTHER_QR if standard_multi_reads else ""
    single_payload = "" if standard_multi_reads else OTHER_QR
    monkeypatch.setattr(
        cv2,
        "QRCodeDetectorAruco",
        lambda: SimpleNamespace(detectAndDecodeMulti=lambda _: (True, (QR,), _qr_points(30), ())),
    )
    monkeypatch.setattr(
        cv2,
        "QRCodeDetector",
        lambda: SimpleNamespace(
            detectAndDecodeMulti=lambda _: (
                bool(multi_payload),
                (multi_payload,),
                _qr_points(120),
                (),
            ),
            detectAndDecode=lambda _: (single_payload, _qr_points(120), None),
        ),
    )
    document = _image_bytes(np.full((300, 300), 255, dtype=np.uint8), ".png")

    with pytest.raises(AmbiguousQr, match="different QR"):
        PdfImageQrDecoder().decode(document, "image/png")


@pytest.mark.parametrize("same_position", [True, False])
def test_pdf_retries_decode_at_higher_scale(monkeypatch, same_position):
    def detect_and_decode_multi(pixels):
        if pixels.shape == (600, 600):
            return False, ("",), _qr_points(30) * 2, ()
        assert pixels.shape == (900, 900)
        return True, (QR,), _qr_points(30 if same_position else 120) * 3, ()

    monkeypatch.setattr(
        cv2,
        "QRCodeDetectorAruco",
        lambda: SimpleNamespace(detectAndDecodeMulti=detect_and_decode_multi),
    )
    monkeypatch.setattr(
        cv2,
        "QRCodeDetector",
        lambda: SimpleNamespace(
            detectAndDecodeMulti=lambda _: (False, (), None, ()),
            detectAndDecode=lambda _: ("", None, None),
        ),
    )
    document = _pdf_bytes(np.full((300, 300), 255, dtype=np.uint8))

    if same_position:
        assert PdfImageQrDecoder().decode(document, "application/pdf") == QR
    else:
        with pytest.raises(UnreadableQr, match="QR code is unreadable"):
            PdfImageQrDecoder().decode(document, "application/pdf")


@pytest.mark.parametrize("second_payload", [QR, OTHER_QR])
def test_two_qrs_in_one_photo(second_payload):
    document = _image_bytes(_side_by_side(_qr_image(QR), _qr_image(second_payload)), ".png")

    if second_payload == QR:
        assert PdfImageQrDecoder().decode(document, "image/png") == QR
    else:
        with pytest.raises(AmbiguousQr, match="different QR"):
            PdfImageQrDecoder().decode(document, "image/png")


@pytest.mark.parametrize("another_qr", [False, True])
@pytest.mark.parametrize("media_type", ["application/pdf", "image/png"])
def test_detected_damaged_qr_is_unreadable(another_qr, media_type):
    image = _damaged_qr_image(radius=30 if media_type == "application/pdf" else 24)
    if another_qr:
        image = _side_by_side(_qr_image(QR), image)
    document = _pdf_bytes(image) if media_type == "application/pdf" else _image_bytes(image, ".png")

    with pytest.raises(UnreadableQr, match="QR code is unreadable"):
        PdfImageQrDecoder().decode(document, media_type)


def test_different_qrs_are_ambiguous_even_with_an_unreadable_pdf_page():
    document = _pdf_bytes(_qr_image(QR), _damaged_qr_image(radius=30), _qr_image(OTHER_QR))

    with pytest.raises(AmbiguousQr, match="different QR"):
        PdfImageQrDecoder().decode(document, "application/pdf")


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
