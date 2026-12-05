import json
from datetime import date
from decimal import Decimal

from ledgerlens.models import ExceptionRow, ExtractedInvoice, ExtractedLine, Invoice, Kpis
from ledgerlens.repo import build_invoice_payload, build_line_payloads
from uuid import uuid4


def _no_floats(obj) -> bool:
    if isinstance(obj, float):
        return False
    if isinstance(obj, dict):
        return all(_no_floats(v) for v in obj.values())
    if isinstance(obj, list):
        return all(_no_floats(v) for v in obj)
    return True


def test_postgrest_floats_become_exact_decimals():
    inv = Invoice.model_validate(
        {
            "id": str(uuid4()),
            "status": "extracted",
            "subtotal": 33600.0,
            "vat_amount": 5040.0,
            "total": 38640.0,
            "vendors": {"name": "Al Noor Supplies", "name_ar": "شركة النور للتوريدات"},
            "unknown_column": 1,
        }
    )
    assert inv.total == Decimal("38640.00")
    assert inv.vendor_label("ar") == "شركة النور للتوريدات"
    assert inv.vendor_label("en") == "Al Noor Supplies"


def test_exception_message_picks_language_with_fallback():
    row = ExceptionRow.model_validate(
        {
            "id": str(uuid4()),
            "invoice_id": str(uuid4()),
            "type": "price_mismatch",
            "severity": "high",
            "status": "open",
            "message_en": "Price differs",
            "message_ar": None,
        }
    )
    assert row.message("en") == "Price differs"
    assert row.message("ar") == "Price differs"


def test_kpis_handle_empty_database():
    k = Kpis.from_row({"processed": 0, "auto_matched_pct": None, "money_flagged": None})
    assert k.money_flagged == Decimal("0.00") and k.auto_matched_pct is None
    k = Kpis.from_row({"processed": 3, "auto_matched_pct": 66.7, "money_flagged": 38640.0})
    assert k.auto_matched_pct == Decimal("66.7") and k.money_flagged == Decimal("38640.00")


def test_payloads_send_numerics_as_strings():
    ex = ExtractedInvoice(
        invoice_number="INV-77",
        issue_date=date(2026, 11, 25),
        subtotal="33600",
        vat_amount="5040",
        total="38640",
        lines=[ExtractedLine(sku="LAP-01", qty="10", unit_price="3360", line_total="33600")],
        confidence={"total": 0.9},
    )
    payload = build_invoice_payload(
        ex, user_id=uuid4(), vendor_id=None, file_path="u/f.pdf", content_hash="abc", raw_text="x"
    )
    lines = build_line_payloads(ex, "inv-id")
    assert payload["total"] == "38640.00" and payload["issue_date"] == "2026-11-25"
    assert lines[0]["qty"] == "10.000" and lines[0]["unit_price"] == "3360.00"
    # confidence scores are the only numbers allowed to be floats; money never is
    money_part = {
        **payload,
        "confidence": None,
        "extracted_json": {k: v for k, v in payload["extracted_json"].items() if k != "confidence"},
    }
    assert _no_floats(money_part) and _no_floats(lines)
    json.dumps(payload)  # JSON-serializable as-is
