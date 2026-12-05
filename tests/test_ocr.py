"""OCR tests. Preprocessing tests are pure OpenCV; recognition tests need Tesseract/Poppler
(installed by the setup steps) and are skipped when those tools are absent."""

import io
import time

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from backend.app.schemas import OcrResult, WordBox
from backend.app.services import _tools, ocr

HAVE_TESSERACT = _tools.find_tesseract() is not None
HAVE_POPPLER = _tools.find_poppler() is not None or bool(__import__("shutil").which("pdftoppm"))

LINES = ["Invoice No: INV-77", "Date: 2026-11-25", "PO Number: PO-1001", "Total 38640.00"]


def render(lines=LINES, size=(1240, 700), font_px=44) -> Image.Image:
    img = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(img)
    font = ImageFont.load_default(size=font_px)
    for i, text in enumerate(lines):
        draw.text((60, 60 + i * 110), text, fill="black", font=font)
    return img


def skewed(img: Image.Image, degrees: float) -> Image.Image:
    return img.rotate(degrees, resample=Image.BICUBIC, fillcolor="white")


def test_skew_is_estimated_and_corrected():
    gray = ocr.to_gray(skewed(render(), 3.0))
    angle = ocr.estimate_skew(gray)
    assert 2.0 <= abs(angle) <= 4.0
    fixed = ocr.deskew(gray)
    assert abs(ocr.estimate_skew(fixed)) <= 0.5


def test_straight_page_is_left_alone():
    gray = ocr.to_gray(render())
    assert abs(ocr.estimate_skew(gray)) < ocr.MIN_SKEW_TO_FIX
    assert ocr.deskew(gray) is gray


def test_blank_page_does_not_crash():
    blank = ocr.to_gray(Image.new("RGB", (400, 300), "white"))
    assert ocr.estimate_skew(blank) == 0.0


def test_preprocess_output_is_binary_grayscale_same_size():
    img = render()
    out = ocr.preprocess(img)
    assert out.ndim == 2 and out.dtype == np.uint8
    assert set(np.unique(out)) <= {0, 255}
    assert out.shape == (img.height, img.width)


def test_preprocess_speed_budget_for_a4_300dpi():
    page = Image.new("RGB", (2480, 3508), "white")
    ImageDraw.Draw(page).text((200, 200), "Total 100.00", fill="black", font=ImageFont.load_default(size=60))
    start = time.perf_counter()
    ocr.preprocess(page)
    assert time.perf_counter() - start < 20


def test_words_to_text_orders_lines_and_words():
    def w(text, left, top, line, page=0):
        return WordBox(text=text, conf=0.9, left=left, top=top, width=50, height=20, page=page, block=1, par=1, line=line)

    words = [w("b", 200, 100, 2), w("a", 10, 100, 2), w("top", 10, 10, 1), w("next", 10, 10, 1, page=1)]
    assert ocr.words_to_text(words) == "top\na b\nnext"


def _w(text, left):
    return WordBox(text=text, conf=0.9, left=left, top=0, width=40, height=20, block=1, par=1, line=1)


def test_arabic_line_is_restored_to_logical_order():
    # Tesseract emits words left-to-right: the Arabic label arrives reversed, value first.
    visual = [_w("INV-88", 0), _w("الفاتورة:", 100), _w("رقم", 200)]
    assert ocr.words_to_text(visual) == "رقم الفاتورة: INV-88"


def test_latin_line_and_embedded_arabic_in_latin_line():
    assert ocr.words_to_text([_w("Invoice", 0), _w("No:", 100), _w("INV-1", 200)]) == "Invoice No: INV-1"
    visual = [_w("Total", 0), _w("/", 60), _w("الإجمالي", 100), _w("6,672.30", 300)]
    assert ocr.words_to_text(visual) == "Total / الإجمالي 6,672.30"
    # Arabic-Indic digits are numbers (left-to-right), not Arabic words
    assert ocr.words_to_text([_w("١٠٠٫٠٠", 0), _w("الفرعي", 100), _w("المجموع", 200)]) == "المجموع الفرعي ١٠٠٫٠٠"


def test_unreadable_inputs_raise_stable_codes():
    with pytest.raises(ocr.OcrError) as e:
        ocr.load_pages(b"definitely not an image")
    assert e.value.code == "unsupported_file"


@pytest.mark.skipif(not HAVE_TESSERACT, reason="Tesseract not installed")
def test_english_image_roundtrip_with_boxes_and_confidence():
    buf = io.BytesIO()
    skewed(render(), 2.0).save(buf, format="PNG")
    result = ocr.run_ocr(buf.getvalue(), langs="eng")
    assert isinstance(result, OcrResult) and result.pages == 1
    assert "INV-77" in result.text and "38640.00" in result.text
    assert result.words and all(0.0 <= w.conf <= 1.0 and w.width > 0 for w in result.words)
    assert 0.5 < result.mean_confidence <= 1.0


@pytest.mark.skipif(not (HAVE_TESSERACT and HAVE_POPPLER), reason="Tesseract/Poppler not installed")
def test_multipage_pdf_goes_through_pdf2image():
    buf = io.BytesIO()
    pages = [render(["Invoice No: INV-11"]), render(["Total 5.00"])]
    pages[0].save(buf, format="PDF", save_all=True, append_images=pages[1:])
    result = ocr.run_ocr(buf.getvalue(), langs="eng")
    assert result.pages == 2
    assert {w.page for w in result.words} == {0, 1}
    assert "INV-11" in result.text and "5.00" in result.text


@pytest.mark.skipif(not HAVE_TESSERACT, reason="Tesseract not installed")
def test_arabic_language_data_is_available():
    ocr._configure("eng+ara", None)  # raises OcrError if ara.traineddata is missing


@pytest.mark.skipif(not HAVE_TESSERACT, reason="Tesseract not installed")
def test_missing_language_is_reported():
    with pytest.raises(ocr.OcrError) as e:
        ocr._configure("eng+xyz", None)
    assert e.value.code == "language_missing:xyz"
