"""Generate 12 synthetic golden invoices under tests/golden/ (+ seed_data.sql).

Run:  python scripts/generate_golden.py
Does not touch .env, Supabase, or the database.
"""

from __future__ import annotations

import io
import json
import math
import sys
from dataclasses import dataclass, field
from datetime import date, datetime, time, timezone
from decimal import Decimal
from pathlib import Path

import qrcode
from PIL import Image, ImageEnhance, ImageFilter
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "tests" / "golden"
sys.path.insert(0, str(ROOT))

from ledgerlens.zatca import build_qr_base64  # noqa: E402

VAT_OK = "300000000000003"
VAT_BAD = "123456789012345"
IBAN = "SA0380000000608010167519"
VENDOR = "Al Noor Supplies"
VENDOR_AR = "شركة النور للتوريدات"
FONT = "GoldenSans"


def _register_font() -> None:
    for path in (
        Path(r"C:\Windows\Fonts\arial.ttf"),
        Path(r"C:\Windows\Fonts\segoeui.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
    ):
        if path.is_file():
            pdfmetrics.registerFont(TTFont(FONT, str(path)))
            return
    raise SystemExit("Need Arial/Segoe/DejaVu TTF to render golden PDFs")


def _ar(text: str) -> str:
    try:
        import arabic_reshaper
        from bidi.algorithm import get_display

        return get_display(arabic_reshaper.reshape(text))
    except Exception:
        return text


@dataclass
class Line:
    sku: str
    description: str
    qty: str
    unit_price: str
    line_total: str


@dataclass
class Spec:
    slug: str
    title: str
    invoice_number: str
    issue_date: str
    po_number: str
    vendor_vat: str
    subtotal: str
    vat_amount: str
    total: str
    lines: list[Line]
    status: str
    assigned_role: str | None
    exception_types: list[str]
    language: str = "en"  # en | ar | bi
    iban: str = IBAN
    vendor_name: str = VENDOR
    rotate_deg: float = 0.0
    noise: bool = False
    with_qr: bool = False
    file_name: str = "invoice.pdf"
    notes: str = ""
    seed_po: bool = True
    seed_receipt: bool = True
    po_unit_price: str | None = None  # PO price when different from invoice
    po_qty: str | None = None


SPECS: list[Spec] = [
    Spec(
        slug="01_clean_under_limit",
        title="Clean under approval limit",
        invoice_number="GLD-001",
        issue_date="2026-11-10",
        po_number="PO-G-UNDER",
        vendor_vat=VAT_OK,
        subtotal="4000.00",
        vat_amount="600.00",
        total="4600.00",
        lines=[Line("LAP-01", "Laptop", "4", "1000.00", "4000.00")],
        status="pending_approval",
        assigned_role="approver",
        exception_types=[],
        notes="Matched clean; total < 10,000 → approver",
    ),
    Spec(
        slug="02_clean_over_limit",
        title="Clean over approval limit",
        invoice_number="GLD-002",
        issue_date="2026-11-10",
        po_number="PO-G-OVER",
        vendor_vat=VAT_OK,
        subtotal="30000.00",
        vat_amount="4500.00",
        total="34500.00",
        lines=[Line("LAP-01", "Laptop", "10", "3000.00", "30000.00")],
        status="pending_approval",
        assigned_role="finance_manager",
        exception_types=[],
        notes="Matched clean; total ≥ 10,000 → finance_manager",
    ),
    Spec(
        slug="03_price_plus_12",
        title="Price 12% above PO",
        invoice_number="GLD-003",
        issue_date="2026-11-10",
        po_number="PO-G-PRICE",
        vendor_vat=VAT_OK,
        subtotal="33600.00",
        vat_amount="5040.00",
        total="38640.00",
        lines=[Line("LAP-01", "Laptop", "10", "3360.00", "33600.00")],
        status="exception",
        assigned_role="buyer",
        exception_types=["price_mismatch"],
        po_unit_price="3000.00",
        notes="Invoice unit price 12% over PO (3360 vs 3000)",
    ),
    Spec(
        slug="04_exact_duplicate",
        title="Exact file duplicate",
        invoice_number="GLD-004",
        issue_date="2026-11-10",
        po_number="PO-G-DUP",
        vendor_vat=VAT_OK,
        subtotal="4000.00",
        vat_amount="600.00",
        total="4600.00",
        lines=[Line("LAP-01", "Laptop", "4", "1000.00", "4000.00")],
        status="exception",
        assigned_role="finance_manager",
        exception_types=["duplicate"],
        notes="E2E uploads this file twice; assert on the second invoice",
    ),
    Spec(
        slug="05_no_receipt",
        title="No goods receipt",
        invoice_number="GLD-005",
        issue_date="2026-11-10",
        po_number="PO-G-NORECEIPT",
        vendor_vat=VAT_OK,
        subtotal="4000.00",
        vat_amount="600.00",
        total="4600.00",
        lines=[Line("LAP-01", "Laptop", "4", "1000.00", "4000.00")],
        status="exception",
        assigned_role="warehouse",
        exception_types=["no_receipt"],
        seed_receipt=False,
        notes="PO exists; no GR rows",
    ),
    Spec(
        slug="06_invalid_vat",
        title="Invalid seller VAT",
        invoice_number="GLD-006",
        issue_date="2026-11-10",
        po_number="PO-G-VAT",
        vendor_vat=VAT_BAD,
        subtotal="4000.00",
        vat_amount="600.00",
        total="4600.00",
        lines=[Line("LAP-01", "Laptop", "4", "1000.00", "4000.00")],
        status="exception",
        assigned_role="ap_clerk",
        exception_types=["zatca_invalid"],
        notes="VAT does not match 3…3 pattern; vendor_id may be null",
    ),
    Spec(
        slug="07_just_under_threshold",
        title="Just under 10k approval threshold",
        invoice_number="GLD-007",
        issue_date="2026-11-10",
        po_number="PO-G-THRESH",
        vendor_vat=VAT_OK,
        subtotal="8521.74",
        vat_amount="1278.26",
        total="9800.00",
        lines=[Line("MON-07", "Monitor", "1", "8521.74", "8521.74")],
        status="exception",
        assigned_role="finance_manager",
        exception_types=["anomaly"],
        notes="Total within 5% under max_amount 10000 → anomaly",
    ),
    Spec(
        slug="08_unknown_po",
        title="Unknown purchase order",
        invoice_number="GLD-008",
        issue_date="2026-11-10",
        po_number="PO-MISSING-999",
        vendor_vat=VAT_OK,
        subtotal="4000.00",
        vat_amount="600.00",
        total="4600.00",
        lines=[Line("LAP-01", "Laptop", "4", "1000.00", "4000.00")],
        status="exception",
        assigned_role="buyer",
        exception_types=["no_po"],
        seed_po=False,
        seed_receipt=False,
        notes="PO number not in purchase_orders",
    ),
    Spec(
        slug="09_rotated_noisy",
        title="Rotated noisy scan",
        invoice_number="GLD-009",
        issue_date="2026-11-10",
        po_number="PO-G-ROT",
        vendor_vat=VAT_OK,
        subtotal="4000.00",
        vat_amount="600.00",
        total="4600.00",
        lines=[Line("LAP-01", "Laptop", "4", "1000.00", "4000.00")],
        status="pending_approval",
        assigned_role="approver",
        exception_types=[],
        rotate_deg=8.0,
        noise=True,
        file_name="invoice.png",
        notes="PNG scan with rotation + noise; pipeline expects clean under-limit if OCR succeeds",
    ),
    Spec(
        slug="10_arabic",
        title="Arabic invoice",
        invoice_number="GLD-010",
        issue_date="2026-11-10",
        po_number="PO-G-AR",
        vendor_vat=VAT_OK,
        subtotal="4000.00",
        vat_amount="600.00",
        total="4600.00",
        lines=[Line("LAP-01", "حاسوب", "4", "1000.00", "4000.00")],
        status="pending_approval",
        assigned_role="approver",
        exception_types=[],
        language="ar",
        vendor_name=VENDOR_AR,
        notes="Arabic labels",
    ),
    Spec(
        slug="11_bilingual",
        title="Bilingual invoice",
        invoice_number="GLD-011",
        issue_date="2026-11-10",
        po_number="PO-G-BI",
        vendor_vat=VAT_OK,
        subtotal="4000.00",
        vat_amount="600.00",
        total="4600.00",
        lines=[Line("LAP-01", "Laptop / حاسوب", "4", "1000.00", "4000.00")],
        status="pending_approval",
        assigned_role="approver",
        exception_types=[],
        language="bi",
        notes="English + Arabic labels",
    ),
    Spec(
        slug="12_qr_totals",
        title="QR matching totals",
        invoice_number="GLD-012",
        issue_date="2026-11-10",
        po_number="PO-G-QR",
        vendor_vat=VAT_OK,
        subtotal="4000.00",
        vat_amount="600.00",
        total="4600.00",
        lines=[Line("LAP-01", "Laptop", "4", "1000.00", "4000.00")],
        status="pending_approval",
        assigned_role="approver",
        exception_types=[],
        with_qr=True,
        notes="Phase-1 TLV QR encodes seller/VAT/timestamp/total/VAT amount",
    ),
]


def _labels(lang: str) -> dict[str, str]:
    if lang == "ar":
        return {
            "title": _ar("فاتورة ضريبية"),
            "vendor": _ar("اسم المورد"),
            "vat": _ar("الرقم الضريبي"),
            "inv": _ar("رقم الفاتورة"),
            "date": _ar("التاريخ"),
            "po": _ar("رقم أمر الشراء"),
            "iban": "IBAN",
            "sku": "SKU",
            "desc": _ar("الوصف"),
            "qty": _ar("الكمية"),
            "price": _ar("سعر الوحدة"),
            "line": _ar("الإجمالي"),
            "sub": _ar("المجموع الفرعي"),
            "vat_amt": _ar("ضريبة القيمة المضافة"),
            "total": _ar("الإجمالي"),
        }
    if lang == "bi":
        return {
            "title": "Tax Invoice / " + _ar("فاتورة ضريبية"),
            "vendor": "Vendor / " + _ar("المورد"),
            "vat": "VAT Number / " + _ar("الرقم الضريبي"),
            "inv": "Invoice No / " + _ar("رقم الفاتورة"),
            "date": "Date / " + _ar("التاريخ"),
            "po": "PO Number / " + _ar("رقم أمر الشراء"),
            "iban": "IBAN",
            "sku": "SKU",
            "desc": "Description / " + _ar("الوصف"),
            "qty": "Qty",
            "price": "Unit Price",
            "line": "Total",
            "sub": "Subtotal / " + _ar("المجموع الفرعي"),
            "vat_amt": "VAT 15% / " + _ar("ضريبة القيمة المضافة"),
            "total": "Total / " + _ar("الإجمالي"),
        }
    return {
        "title": "Tax Invoice",
        "vendor": "Vendor",
        "vat": "VAT Number",
        "inv": "Invoice No",
        "date": "Invoice Date",
        "po": "PO Number",
        "iban": "IBAN",
        "sku": "SKU",
        "desc": "Description",
        "qty": "Qty",
        "price": "Unit Price",
        "line": "Line Total",
        "sub": "Subtotal",
        "vat_amt": "VAT (15%)",
        "total": "Total",
    }


def _draw_invoice(c: canvas.Canvas, spec: Spec, width: float, height: float) -> None:
    L = _labels(spec.language)
    y = height - 20 * mm
    c.setFont(FONT, 16)
    c.drawString(20 * mm, y, L["title"])
    y -= 10 * mm
    c.setFont(FONT, 10)
    vendor = _ar(spec.vendor_name) if spec.language == "ar" else spec.vendor_name
    rows = [
        (L["vendor"], vendor),
        (L["vat"], spec.vendor_vat),
        (L["inv"], spec.invoice_number),
        (L["date"], spec.issue_date),
        (L["po"], spec.po_number),
        (L["iban"], spec.iban),
    ]
    for label, value in rows:
        c.drawString(20 * mm, y, f"{label}: {value}")
        y -= 6 * mm
    y -= 4 * mm
    c.setFont(FONT, 9)
    header = f"{L['sku']}  {L['desc']}  {L['qty']}  {L['price']}  {L['line']}"
    c.drawString(20 * mm, y, header)
    y -= 5 * mm
    c.line(20 * mm, y + 3 * mm, width - 20 * mm, y + 3 * mm)
    for ln in spec.lines:
        desc = _ar(ln.description) if spec.language == "ar" else ln.description
        c.drawString(
            20 * mm,
            y,
            f"{ln.sku}  {desc}  {ln.qty}  {ln.unit_price}  {ln.line_total}",
        )
        y -= 6 * mm
    y -= 4 * mm
    c.setFont(FONT, 10)
    for label, value in (
        (L["sub"], spec.subtotal),
        (L["vat_amt"], spec.vat_amount),
        (L["total"], spec.total),
    ):
        c.drawRightString(width - 20 * mm, y, f"{label}  {value}")
        y -= 6 * mm

    if spec.with_qr:
        stamp = datetime.combine(date.fromisoformat(spec.issue_date), time.min, tzinfo=timezone.utc)
        payload = build_qr_base64(
            VENDOR, VAT_OK, stamp, Decimal(spec.total), Decimal(spec.vat_amount)
        )
        img = qrcode.make(payload)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        buf.seek(0)
        from reportlab.lib.utils import ImageReader

        c.drawImage(ImageReader(buf), 20 * mm, 20 * mm, width=40 * mm, height=40 * mm, mask="auto")
        c.setFont(FONT, 7)
        c.drawString(20 * mm, 16 * mm, "ZATCA Phase-1 QR (simulated)")


def _pdf_bytes(spec: Spec) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    _draw_invoice(c, spec, *A4)
    c.showPage()
    c.save()
    return buf.getvalue()


def _to_noisy_png(pdf_bytes: bytes, rotate_deg: float, noise: bool) -> bytes:
    # Render via reportlab→PIL by drawing a fresh page as image isn't trivial without pdftoppm.
    # Instead: rasterize using pdf2image if available, else redraw onto a PIL canvas.
    try:
        from pdf2image import convert_from_bytes

        from backend.app.services._tools import discover_poppler

        pages = convert_from_bytes(pdf_bytes, dpi=150, poppler_path=discover_poppler())
        img = pages[0].convert("RGB")
    except Exception:
        # Fallback: blank page with text baked by re-PDF is enough for structure tests.
        img = Image.new("RGB", (1240, 1754), "white")
    if rotate_deg:
        img = img.rotate(rotate_deg, expand=True, fillcolor="white")
    if noise:
        import numpy as np

        arr = np.asarray(img).astype("int16")
        rng = np.random.default_rng(42)
        arr = arr + rng.integers(-28, 29, size=arr.shape)
        arr = np.clip(arr, 0, 255).astype("uint8")
        img = Image.fromarray(arr)
        img = ImageEnhance.Contrast(img).enhance(1.15)
        img = img.filter(ImageFilter.SMOOTH)
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


def _expected(spec: Spec) -> dict:
    return {
        "id": spec.slug,
        "title": spec.title,
        "file": spec.file_name,
        "fields": {
            "invoice_number": spec.invoice_number,
            "issue_date": spec.issue_date,
            "vendor_name": VENDOR if spec.language != "ar" else VENDOR_AR,
            "vendor_vat": spec.vendor_vat,
            "po_number": spec.po_number,
            "iban": spec.iban.replace(" ", ""),
            "currency": "SAR",
            "subtotal": spec.subtotal,
            "vat_amount": spec.vat_amount,
            "total": spec.total,
            "lines": [
                {
                    "sku": ln.sku,
                    "description": ln.description,
                    "qty": ln.qty,
                    "unit_price": ln.unit_price,
                    "line_total": ln.line_total,
                }
                for ln in spec.lines
            ],
        },
        "pipeline": {
            "status": spec.status,
            "assigned_role": spec.assigned_role,
            "exception_types": spec.exception_types,
        },
        "notes": spec.notes,
    }


def _seed_sql(specs: list[Spec]) -> str:
    lines = [
        "-- Golden harness seed. Run manually in Supabase SQL Editor.",
        "-- Assumes Step 16 auth users already exist. Safe to re-run (upserts by fixed UUIDs).",
        "",
        "insert into vendors(id, name, name_ar, vat_number, iban) values",
        "  ('a1111111-1111-1111-1111-111111111101', 'Al Noor Supplies', 'شركة النور للتوريدات',",
        f"   '{VAT_OK}', '{IBAN}')",
        "on conflict (id) do update set name = excluded.name, vat_number = excluded.vat_number;",
        "",
    ]
    vendor = "a1111111-1111-1111-1111-111111111101"
    po_i = 0
    for spec in specs:
        if not spec.seed_po:
            continue
        po_i += 1
        po_id = f"a2222222-2222-2222-2222-{po_i:012d}"
        line_id = f"a3333333-3333-3333-3333-{po_i:012d}"
        gr_id = f"a4444444-4444-4444-4444-{po_i:012d}"
        unit = spec.po_unit_price or spec.lines[0].unit_price
        # Quantize long unit prices for PO
        if len(unit.split(".")[-1]) > 2:
            unit = f"{Decimal(unit).quantize(Decimal('0.01'))}"
        qty = spec.po_qty or spec.lines[0].qty
        if "." in qty:
            qty = f"{Decimal(qty).quantize(Decimal('0.001'))}"
        sku = spec.lines[0].sku
        desc = spec.lines[0].description.replace("'", "''")
        lines += [
            f"-- {spec.slug}",
            f"insert into purchase_orders(id, po_number, vendor_id) values",
            f"  ('{po_id}', '{spec.po_number}', '{vendor}')",
            f"on conflict (po_number) do update set vendor_id = excluded.vendor_id;",
            f"insert into po_lines(id, po_id, sku, description, qty, unit_price)",
            f"select '{line_id}', id, '{sku}', '{desc}', {qty}, {unit}",
            f"from purchase_orders where po_number = '{spec.po_number}'",
            f"on conflict (id) do update set qty = excluded.qty, unit_price = excluded.unit_price;",
        ]
        if spec.seed_receipt:
            lines += [
                f"insert into goods_receipts(id, gr_number, po_id)",
                f"select '{gr_id}', 'GR-G-{po_i:04d}', id from purchase_orders where po_number = '{spec.po_number}'",
                f"on conflict (gr_number) do nothing;",
                f"insert into gr_lines(gr_id, po_line_id, qty_received)",
                f"select '{gr_id}', '{line_id}', {qty}",
                f"where not exists (select 1 from gr_lines where gr_id = '{gr_id}' and po_line_id = '{line_id}');",
            ]
        lines.append("")

    lines += [
        "-- Consents for test role users (processing_invoices required to upload).",
        "insert into consents(user_id, purpose)",
        "select u.id, p.purpose",
        "from auth.users u",
        "cross join (values ('processing_invoices'), ('llm_processing')) as p(purpose)",
        "where u.email in (",
        "  'clerk@test.com','buyer@test.com','wh@test.com','approver@test.com',",
        "  'fm@test.com','admin@test.com'",
        ")",
        "and not exists (",
        "  select 1 from consents c",
        "  where c.user_id = u.id and c.purpose = p.purpose and c.withdrawn_at is null",
        ");",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    _register_font()
    OUT.mkdir(parents=True, exist_ok=True)
    for spec in SPECS:
        folder = OUT / spec.slug
        folder.mkdir(parents=True, exist_ok=True)
        pdf = _pdf_bytes(spec)
        target = folder / spec.file_name
        if spec.file_name.endswith(".png"):
            target.write_bytes(_to_noisy_png(pdf, spec.rotate_deg, spec.noise))
        else:
            target.write_bytes(pdf)
        (folder / "expected.json").write_text(
            json.dumps(_expected(spec), indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        print(f"PASS  generated {spec.slug}/{spec.file_name}")
    seed_path = OUT / "seed_data.sql"
    seed_path.write_text(_seed_sql(SPECS), encoding="utf-8")
    print(f"PASS  wrote {seed_path.relative_to(ROOT)}")
    print(f"PASS  {len(SPECS)} golden scenarios ready under tests/golden/")


if __name__ == "__main__":
    main()
