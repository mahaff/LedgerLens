"""Invoice field extraction.

Two strategies selected by EXTRACTION_MODE:
  rules (default): regex/keyword extraction (EN + AR labels, Arabic-Indic digits) and
                   line-item table detection by clustering OCR word boxes on y.
  llm:             Grok via an OpenAI-compatible API with a strict JSON schema;
                   validated by pydantic; falls back to rules on any failure.
Both return ``InvoiceExtraction`` with per-field confidence and arithmetic flags.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from itertools import combinations
from statistics import median

from ledgerlens.config import AppConfig
from ledgerlens.models import DocType, ExtractedLine
from ledgerlens.money import CENT, money, quantity, to_decimal

from ..schemas import InvoiceExtraction, OcrResult
from . import text_norm
from .validation import TOLERANCE, validate_arithmetic

# ---- pattern building blocks -------------------------------------------------


def ar(phrase: str) -> str:
    """Arabic label as a folded, whitespace-tolerant regex."""
    return r"\s*".join(re.escape(w) for w in text_norm.fold(phrase).split())


_LB = r"(?<![A-Za-z0-9])"
_SEP = r"[ \t]*[:#\-–.]?[ \t]*(?:\n[ \t]*)?"
_ID = r"((?=[A-Z0-9\-/_.]*\d)[A-Z0-9][A-Z0-9\-/_.]{1,29})"
_NUM = r"((?<![\d.,])(?:\d{1,3}(?:,\d{3})+|\d{1,12})(?:\.\d{1,3})?(?![\d,]|[ \t]*%))"
_AMT = r"[^\d\n]{0,30}?(?:\d{1,2}(?:\.\d+)?[ \t]*%[^\d\n]{0,40}?)?" + _NUM
_DATE = r"(\d{4}[-/.]\d{1,2}[-/.]\d{1,2}|\d{1,2}[-/.]\d{1,2}[-/.]\d{4})"
_VAT15 = r"(?<!\d)((?:\d[ ]?){14}\d)(?!\d)"


def _fwd(labels: list[str], tail: str) -> re.Pattern[str]:
    alt = "(?:" + "|".join(labels) + ")"
    return re.compile(rf"{_LB}{alt}(?:[ \t/|]*{alt})*{tail}", re.I)


def _rev(labels: list[str], value: str, gap: str = r"[ \t:]*") -> re.Pattern[str]:
    return re.compile(rf"{value}{gap}(?:{'|'.join(labels)})", re.I)


@dataclass(frozen=True)
class Hit:
    value: str
    span: tuple[int, int]
    full: tuple[int, int]
    base: float


def _search(
    patterns: list[tuple[re.Pattern[str], float]], text: str, *, last: bool = False
) -> Hit | None:
    for pattern, base in patterns:
        found = list(pattern.finditer(text))
        if found:
            m = found[-1] if last else found[0]
            return Hit(m.group(1), m.span(1), m.span(), base)
    return None


def _mask(text: str, span: tuple[int, int]) -> str:
    a, b = span
    return text[:a] + re.sub(r"[^\n]", " ", text[a:b]) + text[b:]


# ---- field patterns ----------------------------------------------------------

_INV_EN = [r"tax\s*invoice\s*(?:no\.?|number|#)", r"invoice\s*(?:no\.?|number|num\.?|#)", r"inv\.?\s*(?:no\.?|#)"]
_INV_AR = [ar("رقم الفاتورة"), ar("رقم فاتورة"), ar("فاتورة رقم")]
INVOICE_NO = [
    (_fwd(_INV_EN + _INV_AR, _SEP + _ID), 0.9),
    (_rev(_INV_AR, _ID), 0.7),
]

_DATE_EN = [r"invoice\s*date", r"issue\s*date", r"date\s*of\s*issue", r"(?<!due\s)(?<!due)date"]
_DATE_AR = [ar("تاريخ الفاتورة"), ar("تاريخ الاصدار"), ar("التاريخ"), ar("تاريخ")]
DATE_LABELLED = [(_fwd(_DATE_EN + _DATE_AR, _SEP + _DATE), 0.9), (_rev(_DATE_AR, _DATE), 0.7)]
DATE_ANY = re.compile(_DATE)

_VATNO_EN = [
    r"vat\s*(?:reg(?:istration)?\.?\s*)?(?:no\.?|number|num\.?|id|#)",
    r"tax\s*(?:reg(?:istration)?\.?\s*)?(?:no\.?|number|num\.?|id|#)",
]
_VATNO_AR = [
    ar("الرقم الضريبي للمورد"),
    ar("الرقم الضريبي"),
    ar("رقم التسجيل الضريبي"),
    ar("رقم ضريبة القيمة المضافة"),
    ar("رقم الضريبة"),
]
VAT_NUMBER = [
    (_fwd(_VATNO_EN + _VATNO_AR, _SEP + _VAT15), 0.9),
    (_rev(_VATNO_AR, _VAT15), 0.7),
    (re.compile(r"(?<!\d)(3\d{13}3)(?!\d)"), 0.6),
]

_VEND_EN = [r"vendor(?:\s*name)?", r"supplier(?:\s*name)?", r"seller(?:\s*name)?", r"sold\s*by", r"company\s*name"]
_VEND_AR = [ar("اسم المورد"), ar("المورد"), ar("اسم البائع"), ar("البائع"), ar("اسم الشركة")]
VENDOR = [(_fwd(_VEND_EN + _VEND_AR, r"[ \t]*[:\-–][ \t]*([^\n]{2,80})"), 0.85)]

_PO_EN = [
    r"p\.?\s?o\.?(?![A-Za-z])(?:\s*(?:no\.?|number|num\.?|#))?",
    r"purchase\s*order(?:\s*(?:no\.?|number|num\.?|#))?",
]
_PO_AR = [ar("رقم امر الشراء"), ar("امر الشراء"), ar("رقم طلب الشراء"), ar("امر شراء")]
PO_NUMBER = [
    (_fwd(_PO_EN + _PO_AR, _SEP + _ID), 0.9),
    (_rev(_PO_AR, _ID), 0.7),
    (re.compile(r"(?<![A-Za-z0-9])(PO[-_]?\d[A-Z0-9\-_]*)", re.I), 0.6),
]

_SUB_EN = [
    r"sub\s*-?\s*total",
    r"total\s*\(?\s*(?:before|excl\w*|excluding|without|ex)\.?\s*(?:vat|tax)\)?",
    r"taxable\s*(?:amount|value|total)",
    r"amount\s*before\s*(?:vat|tax)",
    r"net\s*(?:amount|total)",
]
_SUB_AR = [
    ar("المجموع الفرعي"),
    ar("الاجمالي قبل الضريبة"),
    ar("المبلغ قبل الضريبة"),
    ar("الاجمالي بدون ضريبة"),
    ar("الاجمالي غير شامل الضريبة"),
    ar("المبلغ الخاضع للضريبة"),
    ar("الاجمالي الخاضع للضريبة"),
]
SUBTOTAL = [(_fwd(_SUB_EN + _SUB_AR, _AMT), 0.9), (_rev(_SUB_AR, _NUM, r"[^\d\n]{0,15}?"), 0.7)]

_NOT_EXCL = r"(?!\s*\(?\s*(?:before|excl|excluding|without|ex\b))"
_TOT_STRONG_EN = [
    r"grand\s*total",
    r"total\s*due",
    r"amount\s*due",
    r"total\s*amount",
    r"total\s*\(?\s*(?:incl\w*|including|with|inc)\.?\s*(?:vat|tax)\)?",
    r"net\s*payable",
    r"balance\s*due",
]
_TOT_STRONG_AR = [
    ar("الاجمالي شامل الضريبة"),
    ar("الاجمالي مع الضريبة"),
    ar("المبلغ الاجمالي"),
    ar("اجمالي المبلغ المستحق"),
    ar("المبلغ المستحق"),
    ar("الاجمالي النهائي"),
    ar("اجمالي الفاتورة"),
    ar("المجموع الكلي"),
    ar("اجمالي المبلغ"),
]
_TOT_GENERIC_EN = [r"(?<!sub)(?<!sub )(?<!sub-)total"]
_TOT_GENERIC_AR = [ar("الاجمالي"), ar("المجموع")]
_TOT_NEG = (
    r"(?!\s*(?:before|excl|excluding|without|vat|tax|qty|quantity|items|discount|"
    + "|".join(text_norm.fold(w) for w in ("قبل", "بدون", "غير", "الفرعي", "الضريبة", "ضريبة"))
    + r"))"
)
TOTAL = [
    (_fwd(_TOT_STRONG_EN + _TOT_STRONG_AR, _NOT_EXCL + _AMT), 0.95),
    (_rev(_TOT_STRONG_AR, _NUM, r"[^\d\n]{0,15}?"), 0.75),
    (_fwd(_TOT_GENERIC_EN + _TOT_GENERIC_AR, _TOT_NEG + _AMT), 0.85),
    (_rev(_TOT_GENERIC_AR, _NUM, r"[^\d\n]{0,15}?"), 0.65),
]

_VAT_AR_LB = r"(?<!" + text_norm.fold("رقم") + r"\s)"
_VAT_EN = [
    r"total\s*vat",
    r"vat\s*amount",
    r"vat(?!\s*(?:no\b|number|reg|#|id\b))",
    r"tax\s*amount",
    r"tax(?!\s*(?:no\b|number|reg|#|id\b|invoice))",
]
_VAT_AR = [_VAT_AR_LB + ar("ضريبة القيمة المضافة"), ar("الضريبة"), ar("ضريبة")]
VAT_AMOUNT = [(_fwd(_VAT_EN + _VAT_AR, _AMT), 0.9), (_rev(_VAT_AR, _NUM, r"[^\d\n]{0,15}?"), 0.7)]

IBAN = re.compile(r"(?<![A-Z0-9])SA\d{22}(?!\d)")

# Prefer ISO codes over symbols when both appear.
_CURRENCY_CODE = re.compile(r"(?<![A-Za-z])(SAR|USD|EUR|GBP|AED)(?![A-Za-z])", re.I)
_CURRENCY_SYMBOLS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"ر\.?\s*س\.?|" + re.escape("﷼") + r"|" + ar("ريال")), "SAR"),
    (re.compile(r"(?<![A-Za-z])(?:US\s*)?\$"), "USD"),
    (re.compile(r"€"), "EUR"),
    (re.compile(r"£"), "GBP"),
]

_CREDIT_HINT = re.compile(
    r"credit\s*note|credit\s*memo|"
    + "|".join(ar(p) for p in ("اشعار دائن", "إشعار دائن", "اشعار دائن", "مذكرة دائن", "اشعار إضافة")),
    re.I,
)
# Also match folded Arabic without hamza variants already covered by fold().
_CREDIT_HINT_FOLD = re.compile(
    r"credit\s*note|credit\s*memo|" + ar("اشعار دائن") + r"|" + ar("مذكرة دائن"),
    re.I,
)

_REF_EN = [
    r"original\s*invoice(?:\s*(?:no\.?|number|#))?",
    r"ref(?:erence)?\.?\s*invoice(?:\s*(?:no\.?|number|#))?",
    r"related\s*invoice(?:\s*(?:no\.?|number|#))?",
    r"against\s*invoice(?:\s*(?:no\.?|number|#))?",
]
_REF_AR = [
    ar("الفاتورة الاصلية"),
    ar("الفاتورة الأصلية"),
    ar("فاتورة مرجعية"),
    ar("رقم الفاتورة المرجعية"),
    ar("اشارة الى الفاتورة"),
]
RELATED_INVOICE = [
    (_fwd(_REF_EN + _REF_AR, _SEP + _ID), 0.9),
    (_rev(_REF_AR, _ID), 0.7),
]

_TITLE_WORDS = re.compile(
    r"\b(?:invoice|tax|receipt|bill|vat|date|page|total|purchase|order|number|no\.?|tel|phone|fax|email|www|iban|cr|credit|memo)\b"
    + "|"
    + "|".join(
        text_norm.fold(w)
        for w in ("فاتورة", "فاتوره", "ضريب", "ايصال", "تاريخ", "رقم", "الاجمالي", "هاتف", "اشعار", "دائن")
    ),
    re.I,
)


def detect_doc_type(text: str) -> DocType:
    folded = text_norm.fold(text_norm.clean(text))
    return DocType.credit_note if _CREDIT_HINT_FOLD.search(folded) else DocType.invoice


def detect_currency(text: str) -> str:
    clean = text_norm.clean(text)
    if m := _CURRENCY_CODE.search(clean):
        return m.group(1).upper()
    folded = text_norm.fold(clean)
    for pattern, code in _CURRENCY_SYMBOLS:
        if pattern.search(clean) or pattern.search(folded):
            return code
    return "SAR"


def _abs_money(value: Decimal | None) -> Decimal | None:
    """Credit-note OCR often prints negatives; storage is always positive."""
    return None if value is None else money(abs(value))

# ---- confidence helpers --------------------------------------------------------


def _word_conf_index(words) -> dict[str, list[float]]:
    index: dict[str, list[float]] = {}
    for w in words:
        index.setdefault(text_norm.clean(w.text).lower(), []).append(w.conf)
    return index


def _value_conf(raw: str, index: dict[str, list[float]], doc_mean: float) -> float:
    """Mean OCR confidence of the words making up ``raw`` (document mean when unmatched)."""
    if not index:
        return 1.0
    scores: list[float] = []
    for token in text_norm.clean(raw).lower().split():
        hits = index.get(token)
        scores.append(sum(hits) / len(hits) if hits else doc_mean)
    return sum(scores) / len(scores) if scores else doc_mean


# ---- scalar fields -------------------------------------------------------------


def _parse_date(raw: str) -> date | None:
    parts = re.split(r"[-/.]", raw)
    try:
        nums = [int(p) for p in parts]
        y, m, d = nums if len(parts[0]) == 4 else (nums[2], nums[1], nums[0])
        if not 1990 <= y <= 2100:  # also skips Hijri years (14xx)
            return None
        if m > 12 >= d:
            m, d = d, m
        return date(y, m, d)
    except (ValueError, IndexError):
        return None


def _find_date(folded: str) -> tuple[date, str, float] | None:
    for pattern, base in DATE_LABELLED:
        for m in pattern.finditer(folded):
            if (d := _parse_date(m.group(1))) is not None:
                return d, m.group(1), base
    for m in DATE_ANY.finditer(folded):
        if (d := _parse_date(m.group(1))) is not None:
            return d, m.group(1), 0.6
    return None


def _guess_vendor(lines: list[str]) -> str | None:
    for line in lines[:8]:
        s = line.strip(" \t-–:|*#")
        letters = len(re.findall(r"[A-Za-z\u0600-\u06FF]", s))
        compact = len(s.replace(" ", ""))
        if (
            letters >= 3
            and compact
            and letters / compact > 0.6
            and len(s) <= 80
            and not _TITLE_WORDS.search(text_norm.fold(s))
        ):
            return s
    return None


def _amount(
    patterns, work: str, *, last: bool = True
) -> tuple[Decimal | None, Hit | None, str]:
    hit = _search(patterns, work, last=last)
    if hit is None:
        return None, None, work
    try:
        return money(hit.value), hit, _mask(work, hit.full)
    except ValueError:
        return None, None, work


# ---- line items (table detection) ----------------------------------------------


@dataclass
class Tok:
    text: str
    conf: float


_NUMERIC_TOKEN = re.compile(r"^(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?$")
_SKU_TOKEN = re.compile(r"^(?=[A-Z0-9\-_/.]*[0-9\-])[A-Z0-9][A-Z0-9\-_/.]{1,19}$")
_HEADER_GROUPS = [
    re.compile(text_norm.fold(p), re.I)
    for p in (
        r"description|item|product|particulars|details|الوصف|البيان|الصنف|البند|المنتج",
        r"qty|quantity|الكمية",
        r"unit\s*price|price|rate|سعر\s*الوحدة|السعر|سعر",
        r"total|amount|الاجمالي|المبلغ|المجموع",
    )
]
_MARKER = re.compile(
    text_norm.fold(
        r"sub\s*-?\s*total|grand\s*total|\btotal\b|\bvat\b|\btax\b|المجموع|الاجمالي|ضريبة|ضريبه|discount|amount\s*due"
    ),
    re.I,
)


def build_rows(ocr: OcrResult) -> list[list[Tok]]:
    """Group words into table rows by clustering on the y-centre of their boxes."""
    if not ocr.words:  # text-only input: each text line is a row
        rows = []
        for line in text_norm.clean(ocr.text).splitlines():
            toks = [Tok(m.group(), 1.0) for m in re.finditer(r"\S+", line)]
            if toks:
                rows.append(toks)
        return rows

    tolerance = max(6.0, 0.6 * median(w.height for w in ocr.words))
    rows = []
    for page in sorted({w.page for w in ocr.words}):
        ordered = sorted((w for w in ocr.words if w.page == page), key=lambda w: w.y_center)
        current: list = []
        total_y = 0.0
        for w in ordered:
            if current and abs(w.y_center - total_y / len(current)) > tolerance:
                rows.append(current)
                current, total_y = [], 0.0
            current.append(w)
            total_y += w.y_center
        if current:
            rows.append(current)
    return [
        [Tok(text_norm.clean(w.text), w.conf) for w in sorted(r, key=lambda w: w.left)] for r in rows
    ]


def _row_text(row: list[Tok]) -> str:
    return text_norm.fold(" ".join(t.text for t in row))


def _is_header(row: list[Tok]) -> bool:
    text = _row_text(row)
    return sum(1 for g in _HEADER_GROUPS if g.search(text)) >= 3


def _product_ok(q: Decimal, p: Decimal, t: Decimal) -> bool:
    return q > 0 and abs((q * p).quantize(CENT) - t) <= TOLERANCE


def _pick_columns(values: list[Decimal]) -> tuple[int, int, int] | None:
    """Indices (qty, unit_price, total) satisfying qty*price == total.

    Left-to-right rows prefer the right-most triple; right-to-left (Arabic) rows prefer
    the left-most, so mirrored tables parse too.
    """
    idx = range(len(values))
    for a, b, c in sorted(combinations(idx, 3), key=lambda t: (-t[2], -t[1], -t[0])):
        if _product_ok(values[a], values[b], values[c]):
            return a, b, c
    for a, b, c in sorted(combinations(idx, 3)):
        if _product_ok(values[c], values[b], values[a]):
            return c, b, a
    return None


def _parse_row(row: list[Tok], *, header_found: bool) -> tuple[ExtractedLine, float] | None:
    numeric = [(i, t) for i, t in enumerate(row) if _NUMERIC_TOKEN.match(t.text)]
    words = [t for t in row if not _NUMERIC_TOKEN.match(t.text)]
    if len(numeric) < 3 or not any(re.search(r"[A-Za-z\u0600-\u06FF0-9]", t.text) for t in words):
        return None
    if not any(re.search(r"[A-Za-z\u0600-\u06FF]", t.text) or _SKU_TOKEN.match(t.text) for t in words):
        return None
    values = [to_decimal(t.text) for _, t in numeric]
    picked = _pick_columns(values)
    if picked is None:
        if not header_found:
            return None  # without a header, require the arithmetic to hold
        n = len(values)
        picked = (n - 3, n - 2, n - 1)
    qty_i, price_i, total_i = picked

    sku_tok = next((t for t in (words[0], words[-1]) if _SKU_TOKEN.match(t.text)), None)
    rest = [t.text for t in words if t is not sku_tok]
    line = ExtractedLine(
        sku=sku_tok.text.upper() if sku_tok else None,
        description=" ".join(rest) or None,
        qty=quantity(values[qty_i]),
        unit_price=money(values[price_i]),
        line_total=money(values[total_i]),
    )
    conf = sum(numeric[i][1].conf for i in picked) / 3
    return line, conf


def extract_lines(ocr: OcrResult) -> tuple[list[ExtractedLine], float]:
    rows = build_rows(ocr)
    header = next((i for i, r in enumerate(rows) if _is_header(r)), None)
    candidates = rows[header + 1 :] if header is not None else rows
    lines: list[ExtractedLine] = []
    confs: list[float] = []
    for row in candidates:
        parsed = _parse_row(row, header_found=header is not None)
        if parsed is None:
            if header is not None and _MARKER.search(_row_text(row)):
                break  # reached the totals block
            continue
        lines.append(parsed[0])
        confs.append(parsed[1])
    return lines, (sum(confs) / len(confs) if confs else 0.0)


# ---- strategy 1: rules -----------------------------------------------------------


def extract_with_rules(ocr: OcrResult) -> InvoiceExtraction:
    clean_text, folded = text_norm.prepare(ocr.text)
    index = _word_conf_index(ocr.words)
    doc_mean = ocr.mean_confidence if ocr.words else 1.0
    conf: dict[str, float] = {}

    def score(name: str, hit_value: str | None, base: float) -> None:
        conf[name] = (
            0.0 if hit_value is None else round(base * _value_conf(hit_value, index, doc_mean), 2)
        )

    def scalar(name: str, patterns, upper: bool = False) -> str | None:
        hit = _search(patterns, folded)
        value = None
        if hit:
            value = clean_text[hit.span[0] : hit.span[1]].strip().rstrip(".-/_")
            value = value.upper() if upper else value
        score(name, value, hit.base if hit else 0.0)
        return value

    invoice_number = scalar("invoice_number", INVOICE_NO, upper=True)
    po_number = scalar("po_number", PO_NUMBER, upper=True)

    vat_hit = _search(VAT_NUMBER, folded)
    vendor_vat = re.sub(r"\s+", "", vat_hit.value) if vat_hit else None
    score("vendor_vat", vendor_vat, vat_hit.base if vat_hit else 0.0)

    vendor_name = None
    if hit := _search(VENDOR, folded):
        vendor_name = re.split(r"\s{2,}", clean_text[hit.span[0] : hit.span[1]].strip())[0]
        score("vendor_name", vendor_name, hit.base)
    else:
        vendor_name = _guess_vendor(clean_text.splitlines())
        score("vendor_name", vendor_name, 0.5)

    found = _find_date(folded)
    issue_date = found[0] if found else None
    score("issue_date", found[1] if found else None, found[2] if found else 0.0)

    work = folded
    subtotal, h_sub, work = _amount(SUBTOTAL, work)
    total, h_tot, work = _amount(TOTAL, work)
    vat_amount, h_vat, work = _amount(VAT_AMOUNT, work)
    for name, value, h in (("subtotal", subtotal, h_sub), ("total", total, h_tot), ("vat_amount", vat_amount, h_vat)):
        score(name, h.value if h and value is not None else None, h.base if h else 0.0)

    iban_match = IBAN.search(re.sub(r"\s+", "", folded.upper()))
    iban = iban_match.group() if iban_match else None
    score("iban", iban, 0.9)

    currency = detect_currency(clean_text)
    conf["currency"] = 0.85 if currency != "SAR" or _CURRENCY_CODE.search(clean_text) else 0.6

    doc_type = detect_doc_type(clean_text)
    conf["doc_type"] = 0.9 if doc_type is DocType.credit_note else 0.7

    related_hit = _search(RELATED_INVOICE, folded)
    related_invoice_number = None
    if related_hit:
        related_invoice_number = clean_text[related_hit.span[0] : related_hit.span[1]].strip().rstrip(".-/_").upper()
    score("related_invoice_number", related_invoice_number, related_hit.base if related_hit else 0.0)

    # Credit notes: persist positive amounts only.
    if doc_type is DocType.credit_note:
        subtotal, vat_amount, total = _abs_money(subtotal), _abs_money(vat_amount), _abs_money(total)

    lines, line_conf = extract_lines(ocr)
    if doc_type is DocType.credit_note:
        lines = [
            ExtractedLine(
                sku=ln.sku,
                description=ln.description,
                qty=ln.qty,
                unit_price=_abs_money(ln.unit_price),
                line_total=_abs_money(ln.line_total),
            )
            for ln in lines
        ]
    conf["lines"] = round(line_conf * (doc_mean if index else 1.0), 2) if lines else 0.0

    result = InvoiceExtraction(
        vendor_vat=vendor_vat,
        vendor_name=vendor_name,
        invoice_number=invoice_number,
        issue_date=issue_date,
        currency=currency,
        subtotal=subtotal,
        vat_amount=vat_amount,
        total=total,
        po_number=po_number,
        iban=iban,
        doc_type=doc_type,
        related_invoice_number=related_invoice_number,
        lines=lines,
        confidence=conf,
        mode="rules",
        ocr_mean_confidence=doc_mean,
    )
    result.flags = validate_arithmetic(result)
    return result


def apply_doc_type_override(ex: InvoiceExtraction, override: str | None) -> InvoiceExtraction:
    """Upload-page selector: auto | invoice | credit_note."""
    if not override or override == "auto":
        return ex
    ex.doc_type = DocType(override)
    if ex.doc_type is DocType.credit_note:
        ex.subtotal = _abs_money(ex.subtotal)
        ex.vat_amount = _abs_money(ex.vat_amount)
        ex.total = _abs_money(ex.total)
        ex.lines = [
            ExtractedLine(
                sku=ln.sku,
                description=ln.description,
                qty=ln.qty,
                unit_price=_abs_money(ln.unit_price),
                line_total=_abs_money(ln.line_total),
            )
            for ln in ex.lines
        ]
    return ex


# ---- orchestration ------------------------------------------------------------------


def extract_invoice(
    ocr: OcrResult,
    *,
    mode: str = "rules",
    cfg: AppConfig | None = None,
    allow_llm: bool = True,
) -> InvoiceExtraction:
    """Run the selected strategy. ``allow_llm`` is the caller's consent/setting gate."""
    fell_back = False
    if mode == "llm":
        from .llm_extractor import extract_with_llm

        if allow_llm and cfg is not None and cfg.llm_configured:
            result = extract_with_llm(ocr, cfg)
            if result is not None:
                result.flags = validate_arithmetic(result)
                return result
        fell_back = True
    result = extract_with_rules(ocr)
    result.fell_back = fell_back
    return result
