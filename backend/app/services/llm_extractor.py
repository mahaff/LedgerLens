"""Strategy 2: LLM extraction through an OpenAI-compatible endpoint (Grok, Groq, ...).

Request flow:
  1. response_format = json_schema (strict). If the API answers 400 (the model/provider
     does not support it), retry ONCE with response_format = json_object and the schema
     written into the prompt. The downgrade is remembered per (base_url, model) after it
     succeeds, so later calls do not waste a rate-limited request on the 400.
  2. HTTP 429: retry with exponential backoff (honouring Retry-After, capped), within a
     total wait budget. Exhausted retries give up.
  3. Any failure (other status, network, bad JSON, schema violation) returns None so the
     caller falls back to rules.
The reply is validated with pydantic and every value is grounded against the OCR text.
Only OCR text is sent. Callers must gate on the llm_enabled setting and the user's
llm_processing consent (PDPL).
"""

from __future__ import annotations

import json
import re
import time
from datetime import date
from decimal import Decimal
from typing import Any

import httpx
from pydantic import BaseModel, ConfigDict, ValidationError

from ledgerlens.config import AppConfig
from ledgerlens.models import DocType, ExtractedLine
from ledgerlens.money import money, quantity

from ..schemas import InvoiceExtraction, OcrResult
from . import text_norm

MAX_CHARS = 8000
TIMEOUT_S = 40.0
GROUNDED = 0.85  # value found verbatim in the OCR text
UNGROUNDED = 0.4  # value not found in the OCR text: likely a guess, send to review

MAX_RETRIES_429 = 3  # up to 4 attempts per request
BASE_BACKOFF_S = 1.0  # 1s, 2s, 4s ...
MAX_BACKOFF_S = 30.0  # cap for one wait, including a large Retry-After
MAX_TOTAL_WAIT_S = 45.0  # never block a caller longer than this in total

_sleep = time.sleep  # indirection so tests can run without waiting
_json_object_only: set[tuple[str, str | None]] = set()  # (base_url, model) lacking json_schema

_PROMPT = (
    "You extract fields from OCR text of a Saudi tax invoice or credit note "
    "(English and/or Arabic). Return ONLY JSON matching the schema. "
    "Use null for anything not present in the text; never guess. "
    "Amounts are plain decimal strings with a dot (e.g. \"1234.50\"), always POSITIVE "
    "(if the document shows negatives for a credit note, drop the minus). "
    "dates are YYYY-MM-DD, vendor_vat is the 15-digit seller VAT number, "
    "currency is a 3-letter code (SAR, USD, EUR, GBP, AED); default SAR. "
    "doc_type is \"invoice\" or \"credit_note\" (Credit Note / Credit Memo / إشعار دائن). "
    "related_invoice_number is the original/ref invoice number on a credit note "
    "(Original Invoice / Ref Invoice / الفاتورة الأصلية / فاتورة مرجعية). "
    "Convert Arabic-Indic digits to ASCII digits."
)


class LlmLine(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sku: str | None
    description: str | None
    qty: str | None
    unit_price: str | None
    line_total: str | None


class LlmInvoice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    vendor_name: str | None
    vendor_vat: str | None
    invoice_number: str | None
    issue_date: str | None
    currency: str | None
    doc_type: str | None  # invoice | credit_note
    related_invoice_number: str | None
    subtotal: str | None
    vat_amount: str | None
    total: str | None
    po_number: str | None
    iban: str | None
    lines: list[LlmLine]


def _inline(node: Any, defs: dict[str, Any]) -> Any:
    """Resolve $ref/$defs so the schema is self-contained (strict-mode friendly)."""
    if isinstance(node, dict):
        if "$ref" in node:
            return _inline(defs[node["$ref"].rsplit("/", 1)[-1]], defs)
        return {k: _inline(v, defs) for k, v in node.items() if k not in ("$defs", "title")}
    if isinstance(node, list):
        return [_inline(v, defs) for v in node]
    return node


def json_schema() -> dict[str, Any]:
    raw = LlmInvoice.model_json_schema()
    return _inline(raw, raw.get("$defs", {}))


def _grounded(field: str, value: Any, haystack: str, compact: str) -> bool:
    if value is None:
        return False
    if isinstance(value, Decimal):
        return any(v in haystack for v in {f"{value:,.2f}", f"{value:.2f}", f"{value:f}".rstrip("0").rstrip(".")})
    if isinstance(value, date):
        variants = {
            value.strftime(f)
            for f in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d", "%d.%m.%Y")
        }
        return any(v in haystack for v in variants)
    return re.sub(r"\s+", "", str(value)).lower() in compact


def _pos_money(raw: str | None):
    if not raw:
        return None
    return money(abs(money(raw)))


def to_extraction(data: LlmInvoice, ocr: OcrResult) -> InvoiceExtraction:
    issue = date.fromisoformat(data.issue_date) if data.issue_date else None
    raw_type = (data.doc_type or "invoice").strip().lower().replace(" ", "_")
    doc_type = DocType.credit_note if raw_type in {"credit_note", "creditnote", "credit_memo"} else DocType.invoice
    currency = (data.currency or "SAR").strip().upper() or "SAR"
    lines = [
        ExtractedLine(
            sku=ln.sku,
            description=ln.description,
            qty=quantity(ln.qty) if ln.qty else None,
            unit_price=_pos_money(ln.unit_price),
            line_total=_pos_money(ln.line_total),
        )
        for ln in data.lines
    ]
    values: dict[str, Any] = {
        "vendor_name": data.vendor_name,
        "vendor_vat": re.sub(r"\s+", "", data.vendor_vat) if data.vendor_vat else None,
        "invoice_number": data.invoice_number.upper() if data.invoice_number else None,
        "issue_date": issue,
        "related_invoice_number": (
            data.related_invoice_number.upper() if data.related_invoice_number else None
        ),
        "subtotal": _pos_money(data.subtotal),
        "vat_amount": _pos_money(data.vat_amount),
        "total": _pos_money(data.total),
        "po_number": data.po_number.upper() if data.po_number else None,
        "iban": re.sub(r"\s+", "", data.iban).upper() if data.iban else None,
    }
    haystack = text_norm.clean(ocr.text)
    compact = re.sub(r"\s+", "", haystack).lower()
    confidence = {
        name: (GROUNDED if _grounded(name, v, haystack, compact) else UNGROUNDED) if v is not None else 0.0
        for name, v in values.items()
    }
    confidence["currency"] = GROUNDED if _grounded("currency", currency, haystack, compact) else (
        0.6 if currency == "SAR" else UNGROUNDED
    )
    confidence["doc_type"] = (
        GROUNDED
        if (
            (doc_type is DocType.credit_note and re.search(r"credit|دائن", haystack, re.I))
            or (doc_type is DocType.invoice and not re.search(r"credit\s*note|اشعار دائن|إشعار دائن", haystack, re.I))
        )
        else UNGROUNDED
    )
    confidence["lines"] = (
        GROUNDED
        if lines and all(_grounded("t", ln.line_total, haystack, compact) for ln in lines if ln.line_total is not None)
        else (UNGROUNDED if lines else 0.0)
    )
    return InvoiceExtraction(
        **values,
        currency=currency,
        doc_type=doc_type,
        lines=lines,
        confidence=confidence,
        mode="llm",
        ocr_mean_confidence=ocr.mean_confidence if ocr.words else 1.0,
    )


_FENCE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.DOTALL)


def _strip_fences(content: str) -> str:
    """json_object mode occasionally still wraps the JSON in a markdown fence."""
    match = _FENCE.match(content)
    return match.group(1) if match else content


def reset_capabilities() -> None:
    """Forget remembered json_schema downgrades (used by tests)."""
    _json_object_only.clear()


def _body(cfg: AppConfig, text: str, *, strict_schema: bool) -> dict[str, Any]:
    if strict_schema:
        response_format: dict[str, Any] = {
            "type": "json_schema",
            "json_schema": {"name": "invoice_extraction", "strict": True, "schema": json_schema()},
        }
        system = _PROMPT
    else:
        response_format = {"type": "json_object"}
        schema = json.dumps(json_schema(), separators=(",", ":"))
        system = (
            f"{_PROMPT} Reply with exactly one JSON object that validates against this "
            f"JSON Schema (all keys required, use null when unknown): {schema}"
        )
    return {
        "model": cfg.llm_model,
        "temperature": 0,
        "response_format": response_format,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": text[:MAX_CHARS]},
        ],
    }


def _retry_after(resp: httpx.Response) -> Decimal | None:
    """Seconds from a numeric Retry-After header (the HTTP-date form is ignored)."""
    raw = resp.headers.get("retry-after")
    if raw is None:
        return None
    try:
        seconds = Decimal(str(raw).strip())
    except ArithmeticError:  # InvalidOperation
        return None
    return seconds if seconds.is_finite() and seconds >= 0 else None


def _backoff(attempt: int, retry_after: Decimal | None) -> float:
    delay = BASE_BACKOFF_S * 2**attempt
    if retry_after is not None:
        delay = max(delay, int(retry_after))  # whole seconds are plenty here
    return min(delay, MAX_BACKOFF_S)


def _post(cfg: AppConfig, body: dict[str, Any]) -> httpx.Response | None:
    """POST with 429 backoff. Returns the final response, or None when we should give up."""
    waited = 0.0
    for attempt in range(MAX_RETRIES_429 + 1):
        try:
            resp = httpx.post(
                f"{cfg.llm_base_url.rstrip('/')}/chat/completions",
                headers={"Authorization": f"Bearer {cfg.llm_api_key}"},
                json=body,
                timeout=TIMEOUT_S,
            )
        except httpx.HTTPError:
            return None
        if resp.status_code != 429:
            return resp
        if attempt == MAX_RETRIES_429:
            return None
        delay = _backoff(attempt, _retry_after(resp))
        if waited + delay > MAX_TOTAL_WAIT_S:
            return None
        _sleep(delay)
        waited += delay
    return None


def _complete(cfg: AppConfig, text: str) -> str | None:
    """Model reply text, trying json_schema first and json_object after a 400."""
    key = (cfg.llm_base_url, cfg.llm_model)
    strict = key not in _json_object_only

    resp = _post(cfg, _body(cfg, text, strict_schema=strict))
    if resp is None:
        return None
    if resp.status_code == 400 and strict:
        resp = _post(cfg, _body(cfg, text, strict_schema=False))  # the one and only retry
        if resp is None or resp.status_code != 200:
            return None
        _json_object_only.add(key)
    if resp.status_code != 200:
        return None
    try:
        return resp.json()["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError, ValueError):
        return None


def extract_with_llm(ocr: OcrResult, cfg: AppConfig) -> InvoiceExtraction | None:
    if not cfg.llm_configured or not ocr.text.strip():
        return None
    content = _complete(cfg, ocr.text)
    if content is None:
        return None
    try:
        parsed = LlmInvoice.model_validate(
            json.loads(_strip_fences(content), parse_float=Decimal)  # never binary floats
        )
        return to_extraction(parsed, ocr)  # grounding check happens here
    except (TypeError, ValueError, ValidationError):
        return None
