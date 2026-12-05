import re
from pathlib import Path

from ledgerlens.i18n import catalog, direction, t
from ledgerlens.models import ExceptionStatus, ExceptionType, InvoiceStatus, Role, Severity

ROOT = Path(__file__).resolve().parent.parent


def test_en_and_ar_have_identical_keys():
    assert set(catalog("en")) == set(catalog("ar"))


def test_no_empty_translations_and_placeholders_match():
    fields = re.compile(r"\{(\w+)\}")
    for key, en in catalog("en").items():
        ar = catalog("ar")[key]
        assert ar.strip(), key
        assert set(fields.findall(en)) == set(fields.findall(ar)), key


def test_every_static_key_used_in_code_exists():
    pattern = re.compile(r"""\b(?:tr|t)\(\s*["']([\w.]+)["']""")
    used: set[str] = set()
    for path in [ROOT / "app.py", *(ROOT / "ledgerlens").rglob("*.py"), *(ROOT / "backend").rglob("*.py")]:
        used |= set(pattern.findall(path.read_text(encoding="utf-8")))
    assert used, "scanner found nothing"
    assert used <= set(catalog("en")), sorted(used - set(catalog("en")))


def test_dynamic_enum_keys_exist():
    keys = set(catalog("en"))
    from ledgerlens.models import DocType
    from typing import get_args

    from backend.app.schemas import FlagCode

    for prefix, enum in (
        ("status", InvoiceStatus),
        ("etype", ExceptionType),
        ("exstatus", ExceptionStatus),
        ("sev", Severity),
        ("role", Role),
        ("doctype", DocType),
    ):
        assert {f"{prefix}.{m.value}" for m in enum} <= keys, prefix
    assert {f"flag.{c}" for c in get_args(FlagCode)} <= keys
    assert {f"field.{f}" for f in ("invoice_number", "issue_date", "vendor_vat", "subtotal", "vat_amount", "total", "currency", "doc_type", "related_invoice_number", "total_sar", "exchange_rate")} <= keys
    assert {f"nav.{p}" for p in ("dashboard", "upload", "queue", "audit", "privacy", "rates", "vendor_risk", "auto_approve")} <= keys
    assert {f"risk.level.{lv}" for lv in ("low", "medium", "high")} <= keys
    assert "kpi.touchless" in keys
    assert "upload.auto_approved_route" in keys
    assert {f"privacy.purpose.{p}" for p in ("processing_invoices", "llm_processing", "analytics")} <= keys
    assert {f"privacy.req.{p}" for p in ("access", "correct", "delete")} <= keys
    assert {f"col.{c}" for c in ("sku", "description", "qty", "unit_price", "line_total", "total_sar", "doc_type", "currency")} <= keys
    assert "doctype.auto" in keys
    match_cols = (
        "sku", "po_price", "invoice_price", "price_variance_pct",
        "po_qty", "received_qty", "prior_invoiced_qty", "invoice_qty",
    )
    assert {f"match.{c}" for c in match_cols} <= keys


def test_direction_and_fallback():
    assert direction("ar") == "rtl" and direction("en") == "ltr"
    assert t("missing.key", "ar") == "missing.key"
    assert t("upload.saved", "ar", status="X").endswith("X")
