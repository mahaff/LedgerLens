"""Real Tesseract eng+ara on a rendered Arabic invoice, through extraction (synthetic data)."""

import io
from datetime import date
from decimal import Decimal

import pytest
from PIL import Image, ImageDraw, ImageFont

from backend.app.services import _tools, ocr
from backend.app.services.extraction import extract_with_rules

arabic_reshaper = pytest.importorskip("arabic_reshaper")
bidi = pytest.importorskip("bidi.algorithm")

FONT = r"C:\Windows\Fonts\tahoma.ttf"
pytestmark = pytest.mark.skipif(
    _tools.find_tesseract() is None or not __import__("os").path.exists(FONT),
    reason="needs Tesseract and a Windows Arabic-capable font",
)

LINES = [
    "شركة النور للتوريدات",
    "رقم الفاتورة: INV-88",
    "التاريخ: 2026-11-25",
    "رقم أمر الشراء: PO-1002",
    "المجموع الفرعي 10000.00",
    "ضريبة القيمة المضافة 1500.00",
    "الإجمالي 11500.00",
]


def _shape(text: str) -> str:
    return bidi.get_display(arabic_reshaper.reshape(text))


def _render_png() -> bytes:
    img = Image.new("RGB", (1400, 900), "white")
    draw = ImageDraw.Draw(img)
    font = ImageFont.truetype(FONT, 48)
    for i, text in enumerate(LINES):
        shaped = _shape(text)
        draw.text((1340 - draw.textlength(shaped, font=font), 50 + i * 110), shaped, fill="black", font=font)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_arabic_image_to_structured_fields():
    result = ocr.run_ocr(_render_png(), langs="eng+ara")
    assert result.mean_confidence > 0.6
    ex = extract_with_rules(result)
    assert ex.vendor_name == "شركة النور للتوريدات"
    assert ex.invoice_number == "INV-88"
    assert ex.issue_date == date(2026, 11, 25)
    assert ex.po_number == "PO-1002"
    assert (ex.subtotal, ex.vat_amount, ex.total) == (Decimal("10000.00"), Decimal("1500.00"), Decimal("11500.00"))
    assert ex.flags == []  # 10000 + 1500 == 11500
    assert 0 < ex.confidence["total"] <= 1
