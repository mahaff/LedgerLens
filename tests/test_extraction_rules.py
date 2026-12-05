from datetime import date
from decimal import Decimal

from backend.app.schemas import OcrResult, WordBox
from backend.app.services.extraction import extract_invoice, extract_with_rules
from backend.app.services.text_norm import clean
from tests.samples import SAMPLE_AR, SAMPLE_BILINGUAL, SAMPLE_EN


def D(s: str) -> Decimal:
    return Decimal(s)


def run(text: str):
    return extract_with_rules(OcrResult.from_text(text))


def test_english_invoice():
    ex = run(SAMPLE_EN)
    assert ex.vendor_name == "Al Noor Supplies"
    assert ex.vendor_vat == "300000000000003"
    assert ex.invoice_number == "INV-77"
    assert ex.issue_date == date(2026, 11, 25)  # invoice date, not the due date
    assert ex.po_number == "PO-1001"
    assert ex.iban == "SA0380000000608010167519"
    assert (ex.subtotal, ex.vat_amount, ex.total) == (D("33600.00"), D("5040.00"), D("38640.00"))
    assert len(ex.lines) == 1
    ln = ex.lines[0]
    assert (ln.sku, ln.description, ln.qty, ln.unit_price, ln.line_total) == (
        "LAP-01", "Laptop", D("10.000"), D("3360.00"), D("33600.00"),
    )
    assert ex.flags == [] and not ex.needs_review
    assert ex.mode == "rules" and not ex.fell_back


def test_arabic_invoice_with_arabic_indic_digits():
    assert "٣" in SAMPLE_AR and "300000000000003" not in SAMPLE_AR  # really Arabic digits
    ex = run(SAMPLE_AR)
    assert ex.vendor_name == "شركة النور للتوريدات"
    assert ex.vendor_vat == "300000000000003"
    assert ex.invoice_number == "INV-88"
    assert ex.issue_date == date(2026, 11, 25)
    assert ex.po_number == "PO-1002"
    assert (ex.subtotal, ex.vat_amount, ex.total) == (D("10000.00"), D("1500.00"), D("11500.00"))
    assert [(l.sku, l.qty, l.unit_price, l.line_total) for l in ex.lines] == [
        ("LAP-02", D("5.000"), D("2000.00"), D("10000.00"))
    ]
    assert ex.flags == []


def test_bilingual_invoice_two_lines_and_dmy_date():
    ex = run(SAMPLE_BILINGUAL)
    assert ex.vendor_name.startswith("Al Noor Supplies")
    assert ex.vendor_vat == "300000000000003"
    assert ex.invoice_number == "INV-99"
    assert ex.issue_date == date(2026, 11, 25)  # 25/11/2026 read as DD/MM/YYYY
    assert ex.po_number == "PO-1003"
    assert (ex.subtotal, ex.vat_amount, ex.total) == (D("5802.00"), D("870.30"), D("6672.30"))
    assert [(l.sku, l.qty, l.unit_price, l.line_total) for l in ex.lines] == [
        ("MON-07", D("4.000"), D("1250.50"), D("5002.00")),
        ("KEY-03", D("10.000"), D("80.00"), D("800.00")),
    ]
    assert ex.flags == []
    assert all(ex.confidence[f] > 0 for f in ("invoice_number", "issue_date", "total", "lines"))


def test_vat_number_is_not_taken_as_vat_amount_and_percent_is_not_amount():
    ex = run("VAT Number: 300000000000003\nSubtotal 100.00\nVAT 15% 15.00\nTotal 115.00")
    assert (ex.subtotal, ex.vat_amount, ex.total) == (D("100.00"), D("15.00"), D("115.00"))
    ex = run("VAT Number: 300000000000003\nSubtotal 100.00\nTotal 100.00")
    assert ex.vat_amount is None


def test_subtotal_and_total_labels_do_not_leak_into_each_other():
    ex = run("Total (excl. VAT): 200.00\nVAT: 30.00\nTotal (incl. VAT): 230.00")
    assert (ex.subtotal, ex.vat_amount, ex.total) == (D("200.00"), D("30.00"), D("230.00"))


def test_hijri_date_is_ignored_in_favour_of_gregorian():
    ex = run("Date: 1448/05/10\nIssue Date: 2026-11-25")
    assert ex.issue_date == date(2026, 11, 25)


def test_missing_fields_get_zero_confidence_and_review_flag():
    ex = run("")
    assert ex.total is None and ex.lines == []
    assert ex.confidence["total"] == 0.0
    assert ex.needs_review
    assert [f.code for f in ex.flags] == ["missing_amounts"]


def test_arithmetic_failures_are_flagged():
    bad = SAMPLE_EN.replace("Total 38,640.00", "Total 38,000.00").replace(
        "Subtotal 33,600.00", "Subtotal 30,000.00"
    )
    ex = run(bad)
    codes = {f.code for f in ex.flags}
    assert codes == {"total_mismatch", "lines_subtotal_mismatch"}
    mismatch = next(f for f in ex.flags if f.code == "total_mismatch")
    assert mismatch.expected == D("35040.00") and mismatch.actual == D("38000.00")
    assert ex.needs_review


# ---- table detection from word boxes -----------------------------------------------


def _word(text, x, y, page=0, conf=0.95, h=20):
    return WordBox(text=text, conf=conf, left=x, top=y, width=10 * len(text), height=h, page=page)


def test_table_rows_are_clustered_by_y_even_with_ragged_baselines():
    words = [
        # header row
        _word("Description", 10, 100), _word("Qty", 300, 103), _word("Unit", 400, 98),
        _word("Price", 450, 98), _word("Total", 560, 101),
        # row 1 (baseline wobbles by a few pixels)
        _word("LAP-01", 10, 140), _word("Laptop", 90, 144), _word("10", 300, 138),
        _word("3,360.00", 400, 142), _word("33,600.00", 560, 139),
        # row 2
        _word("KEY-03", 10, 180), _word("Keyboard", 90, 183), _word("2", 300, 178),
        _word("80.00", 400, 181), _word("160.00", 560, 179),
        # totals block
        _word("Subtotal", 400, 240), _word("33,760.00", 560, 241),
    ]
    ocr = OcrResult(text="", words=words, mean_confidence=0.95)
    ex = extract_with_rules(ocr)
    assert [(l.sku, l.qty, l.unit_price, l.line_total) for l in ex.lines] == [
        ("LAP-01", D("10.000"), D("3360.00"), D("33600.00")),
        ("KEY-03", D("2.000"), D("80.00"), D("160.00")),
    ]
    assert ex.confidence["lines"] > 0.8


def test_right_to_left_row_order_is_understood():
    # Mirrored table: totals on the left, description on the right.
    words = [
        _word("الإجمالي", 10, 100), _word("سعر", 120, 100), _word("الوحدة", 160, 100),
        _word("الكمية", 300, 100), _word("الوصف", 420, 100),
        _word("10,000.00", 10, 140), _word("2,000.00", 120, 140), _word("5", 300, 140),
        _word("حاسوب", 420, 140), _word("LAP-02", 520, 140),
    ]
    ex = extract_with_rules(OcrResult(text="", words=words))
    assert [(l.sku, l.qty, l.unit_price, l.line_total) for l in ex.lines] == [
        ("LAP-02", D("5.000"), D("2000.00"), D("10000.00"))
    ]


def test_low_ocr_confidence_lowers_field_confidence():
    text = "Invoice No: INV-77\nTotal 100.00"
    words = [_word(w, 10 + 80 * i, 10) for i, w in enumerate(["Invoice", "No:", "INV-77"])]
    words += [_word(w, 10 + 80 * i, 50, conf=0.3) for i, w in enumerate(["Total", "100.00"])]
    ex = extract_with_rules(OcrResult(text=text, words=words, mean_confidence=0.6))
    assert ex.confidence["invoice_number"] > ex.confidence["total"]
    assert ex.confidence["total"] < 0.5


def test_clean_normalizes_digits_and_bidi_marks():
    assert clean("\u200f٣٠٠٫٥٠ ر.س\u00a0x") == "300.50 ر.س x"


def test_default_mode_is_rules_and_llm_without_config_falls_back():
    ocr = OcrResult.from_text(SAMPLE_EN)
    assert extract_invoice(ocr).mode == "rules"
    ex = extract_invoice(ocr, mode="llm", cfg=None)
    assert ex.mode == "rules" and ex.fell_back
