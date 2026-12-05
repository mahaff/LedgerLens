"""Arithmetic sanity checks on extracted amounts (Decimal only).

These flag *extraction* problems (OCR misreads) before saving. Business rules such as
"VAT is 15%" stay in the database function zatca_check.
"""

from decimal import Decimal

from ledgerlens.models import ExtractedInvoice
from ledgerlens.money import CENT

from ..schemas import ArithmeticFlag

TOLERANCE = Decimal("0.02")  # same rounding slack the SQL checks use


def _close(a: Decimal, b: Decimal) -> bool:
    return abs(a - b) <= TOLERANCE


def validate_arithmetic(ex: ExtractedInvoice) -> list[ArithmeticFlag]:
    flags: list[ArithmeticFlag] = []

    missing = [
        name for name in ("subtotal", "vat_amount", "total") if getattr(ex, name) is None
    ]
    if missing:
        flags.append(ArithmeticFlag(code="missing_amounts", detail=",".join(missing)))

    if ex.subtotal is not None and ex.vat_amount is not None and ex.total is not None:
        expected = ex.subtotal + ex.vat_amount
        if not _close(expected, ex.total):
            flags.append(
                ArithmeticFlag(code="total_mismatch", expected=expected, actual=ex.total)
            )

    totals = [ln.line_total for ln in ex.lines]
    if ex.lines and ex.subtotal is not None and all(t is not None for t in totals):
        line_sum = sum((t for t in totals if t is not None), Decimal("0"))
        if not _close(line_sum, ex.subtotal):
            flags.append(
                ArithmeticFlag(
                    code="lines_subtotal_mismatch", expected=line_sum, actual=ex.subtotal
                )
            )

    for ln in ex.lines:
        if ln.qty is not None and ln.unit_price is not None and ln.line_total is not None:
            expected = (ln.qty * ln.unit_price).quantize(CENT)
            if not _close(expected, ln.line_total):
                flags.append(
                    ArithmeticFlag(
                        code="line_total_mismatch",
                        expected=expected,
                        actual=ln.line_total,
                        detail=ln.sku,
                    )
                )
    return flags
