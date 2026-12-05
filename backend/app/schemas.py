"""Pydantic contracts for OCR, extraction and the upload endpoint."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, computed_field

from ledgerlens.models import ExceptionRow, ExtractedInvoice, InvoiceStatus
from ledgerlens.money import OptMoney, OptNum

REQUIRED_FIELDS = ("invoice_number", "issue_date", "vendor_vat", "subtotal", "vat_amount", "total")
LOW_CONFIDENCE = 0.6


class WordBox(BaseModel):
    """One OCR word. Coordinates are pixels on the preprocessed (deskewed) page image."""

    text: str
    conf: float = Field(ge=0.0, le=1.0)
    left: int
    top: int
    width: int
    height: int
    page: int = 0
    block: int = 0
    par: int = 0
    line: int = 0

    @property
    def y_center(self) -> float:
        return self.top + self.height / 2


class OcrResult(BaseModel):
    text: str
    words: list[WordBox] = Field(default_factory=list)
    pages: int = 1
    mean_confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    lang: str = "eng+ara"

    @classmethod
    def from_text(cls, text: str) -> OcrResult:
        """Wrap already-known text (tests, text PDFs). No boxes; confidence is 1.0."""
        return cls(text=text)


FlagCode = Literal[
    "total_mismatch", "lines_subtotal_mismatch", "line_total_mismatch", "missing_amounts"
]


class ArithmeticFlag(BaseModel):
    code: FlagCode
    expected: OptMoney = None
    actual: OptMoney = None
    detail: str | None = None


class InvoiceExtraction(ExtractedInvoice):
    """ExtractedInvoice plus per-field confidence (inherited), arithmetic flags and provenance."""

    mode: Literal["rules", "llm"] = "rules"
    fell_back: bool = False
    ocr_mean_confidence: float = 1.0
    flags: list[ArithmeticFlag] = Field(default_factory=list)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def needs_review(self) -> bool:
        low = any(self.confidence.get(f, 0.0) < LOW_CONFIDENCE for f in REQUIRED_FIELDS)
        return bool(self.flags) or low


class Comparison(BaseModel):
    """One expected-vs-actual check. ``ok`` is the SQL rule's verdict, not recomputed here."""

    expected: OptNum = None
    actual: OptNum = None
    variance: OptNum = None
    variance_pct: OptNum = None
    allowed: OptNum = None
    ok: bool


class LineMatch(BaseModel):
    sku: str | None = None
    issues: list[str] = Field(default_factory=list)  # price_mismatch | qty_mismatch | no_receipt | not_on_po
    not_on_po: bool = False
    price: Comparison | None = None  # PO unit price vs invoice unit price
    quantity: Comparison | None = None  # invoiceable qty vs invoiced qty
    po_qty: OptNum = None
    received_qty: OptNum = None
    prior_invoiced_qty: OptNum = None
    invoice_qty: OptNum = None


class PoLookupInfo(BaseModel):
    found_by: Literal["po_number", "fuzzy", "none"]
    po_number: str | None = None
    score: float | None = None
    reason: str = "ok"  # ok | no_lines | no_vendor | no_candidate | ambiguous | low_score


class MatchReport(BaseModel):
    invoice_id: UUID
    status: InvoiceStatus
    match_status: str  # matched | mismatch | no_po (from match_invoice)
    po: PoLookupInfo
    lines: list[LineMatch]
    exceptions: list[ExceptionRow]  # open exceptions of the match types only
    issues: int


class UploadResponse(BaseModel):
    invoice_id: UUID
    status: InvoiceStatus
    content_hash: str
    file_path: str
    ocr_pages: int
    ocr_mean_confidence: float
    extraction: InvoiceExtraction
    audit_event: bool = Field(
        description="True when the extra UPLOAD event was written via public.log_event "
        "(row-level audit triggers always run regardless)."
    )
