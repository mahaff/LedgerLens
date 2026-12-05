from decimal import Decimal

from backend.app.schemas import InvoiceExtraction
from backend.app.services.validation import validate_arithmetic
from ledgerlens.models import ExtractedLine

D = Decimal


def make(**kw):
    return InvoiceExtraction(**kw)


def codes(ex):
    return [f.code for f in validate_arithmetic(ex)]


def line(q, p, t, sku="A"):
    return ExtractedLine(sku=sku, qty=q, unit_price=p, line_total=t)


def test_consistent_invoice_has_no_flags():
    ex = make(subtotal="200", vat_amount="30", total="230", lines=[line("2", "100", "200")])
    assert codes(ex) == []


def test_tolerance_is_two_cents_not_more():
    assert codes(make(subtotal="100", vat_amount="15", total="115.02")) == []
    assert codes(make(subtotal="100", vat_amount="15", total="115.03")) == ["total_mismatch"]


def test_total_mismatch_reports_expected_and_actual():
    (flag,) = validate_arithmetic(make(subtotal="100", vat_amount="15", total="120"))
    assert (flag.expected, flag.actual) == (D("115.00"), D("120.00"))


def test_lines_must_sum_to_subtotal():
    ex = make(subtotal="300", vat_amount="45", total="345", lines=[line("1", "100", "100"), line("1", "100", "100")])
    (flag,) = validate_arithmetic(ex)
    assert flag.code == "lines_subtotal_mismatch" and flag.expected == D("200.00")


def test_line_math_is_checked_with_fractional_quantities():
    assert codes(make(subtotal="12.50", vat_amount="1.88", total="14.38", lines=[line("2.5", "5.00", "12.50")])) == []
    ex = make(subtotal="13", vat_amount="1.95", total="14.95", lines=[line("2.5", "5.00", "13.00", sku="X1")])
    (flag,) = validate_arithmetic(ex)
    assert flag.code == "line_total_mismatch" and flag.detail == "X1" and flag.expected == D("12.50")


def test_missing_amounts_are_flagged_and_partial_data_does_not_crash():
    (flag,) = validate_arithmetic(make(subtotal="100"))
    assert flag.code == "missing_amounts" and flag.detail == "vat_amount,total"
    assert "missing_amounts" in codes(make(lines=[line("1", "5", None)]))


def test_no_binary_float_noise():
    # 0.1 + 0.2 style traps: three lines of 0.10 must sum to exactly 0.30
    ex = make(subtotal="0.30", vat_amount="0.05", total="0.35", lines=[line("1", "0.10", "0.10")] * 3)
    assert codes(ex) == []
