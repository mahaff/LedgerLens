"""Credit-note extraction and SAR display helpers (mocked; no network/DB)."""

from decimal import Decimal
from uuid import UUID

from backend.app.schemas import OcrResult
from backend.app.services.extraction import detect_currency, detect_doc_type, extract_invoice
from ledgerlens.models import DocType, Invoice, InvoiceStatus
from ledgerlens.money import fmt_money_locale, fmt_sar_equivalent
from ledgerlens.pipeline import CREDIT_NOTE_STEPS, run_pipeline
from ledgerlens.repo import Repo
from tests.conftest import FakeClient
from tests.samples import SAMPLE_CREDIT_AR, SAMPLE_CREDIT_BI, SAMPLE_CREDIT_EN, SAMPLE_USD_INVOICE


def test_detect_credit_note_english_arabic_bilingual():
    assert detect_doc_type(SAMPLE_CREDIT_EN) is DocType.credit_note
    assert detect_doc_type(SAMPLE_CREDIT_AR) is DocType.credit_note
    assert detect_doc_type(SAMPLE_CREDIT_BI) is DocType.credit_note
    assert detect_doc_type("Tax Invoice INV-1") is DocType.invoice


def test_rules_extract_credit_note_en_positive_amounts_and_related():
    ex = extract_invoice(OcrResult.from_text(SAMPLE_CREDIT_EN), mode="rules")
    assert ex.doc_type is DocType.credit_note
    assert ex.related_invoice_number == "INV-77"
    assert ex.currency == "USD"
    assert ex.total is not None and ex.total > 0
    assert ex.subtotal == Decimal("1000.00")
    assert ex.vat_amount == Decimal("150.00")
    assert ex.total == Decimal("1150.00")


def test_rules_extract_credit_note_ar_and_bilingual():
    ar = extract_invoice(OcrResult.from_text(SAMPLE_CREDIT_AR), mode="rules")
    assert ar.doc_type is DocType.credit_note
    assert ar.related_invoice_number == "INV-88"
    assert ar.total == Decimal("230.00")

    bi = extract_invoice(OcrResult.from_text(SAMPLE_CREDIT_BI), mode="rules")
    assert bi.doc_type is DocType.credit_note
    assert bi.related_invoice_number == "INV-99"
    assert bi.currency == "EUR"
    assert bi.total == Decimal("115.00")


def test_detect_currency_symbols_and_codes():
    assert detect_currency("Total 100 SAR") == "SAR"
    assert detect_currency("Amount $1,000.00") == "USD"
    assert detect_currency("Total €50") == "EUR"
    assert detect_currency("Total £10") == "GBP"
    assert detect_currency("الإجمالي ر.س 10") == "SAR"
    assert detect_currency(SAMPLE_USD_INVOICE) == "USD"


def test_usd_invoice_extraction_defaults_not_to_recompute_sar():
    ex = extract_invoice(OcrResult.from_text(SAMPLE_USD_INVOICE), mode="rules")
    assert ex.currency == "USD"
    assert ex.total == Decimal("1150.00")
    # SAR conversion is DB-owned; extraction must not invent total_sar.
    assert not hasattr(ex, "total_sar") or getattr(ex, "total_sar", None) is None


def test_fmt_sar_equivalent_display():
    text = fmt_sar_equivalent(
        Decimal("1000.00"),
        "USD",
        total_sar=Decimal("3750.00"),
        exchange_rate=Decimal("3.75"),
        lang="en",
    )
    assert text == "USD 1,000.00 = SAR 3,750.00 at 3.75"
    ar = fmt_sar_equivalent(
        Decimal("1000.00"),
        "USD",
        total_sar=Decimal("3750.00"),
        exchange_rate=Decimal("3.75"),
        lang="ar",
    )
    assert "USD" in ar and "SAR" in ar and "٣" not in ar  # western digits, Arabic separators
    assert fmt_money_locale(Decimal("1000.00"), "ar") == "1٬000٫00"


def test_invoice_model_holds_db_fx_fields():
    inv = Invoice(
        id=UUID("55555555-5555-5555-5555-555555555555"),
        status=InvoiceStatus.extracted,
        currency="USD",
        total=Decimal("1000.00"),
        total_sar=Decimal("3750.00"),
        exchange_rate=Decimal("3.75"),
        doc_type=DocType.invoice,
    )
    assert inv.total_sar == Decimal("3750.00")
    shown = fmt_sar_equivalent(
        inv.total, inv.currency, total_sar=inv.total_sar, exchange_rate=inv.exchange_rate
    )
    assert "3,750.00" in shown


def test_credit_note_pipeline_skips_match_invoice():
    client = FakeClient(
        {
            "check_credit_note": 1,
            "check_duplicates": 0,
            "zatca_check": 0,
            "check_currency": 0,
            "route_invoice": {"status": "exception", "role": "ap_clerk", "assigned_to": None},
        }
    )
    res = run_pipeline(Repo(client), UUID("55555555-5555-5555-5555-555555555555"), doc_type="credit_note")
    assert [c[0] for c in client.calls] == list(CREDIT_NOTE_STEPS)
    assert res.credit_note_issues == 1
    assert res.match_issues == 0
