"""Pydantic models mirroring the existing Supabase schema (read side + extraction)."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from .money import Money, OptMoney, OptQty, Qty, to_decimal


class Role(StrEnum):
    ap_clerk = "ap_clerk"
    buyer = "buyer"
    warehouse = "warehouse"
    approver = "approver"
    finance_manager = "finance_manager"
    admin = "admin"


class InvoiceStatus(StrEnum):
    uploaded = "uploaded"
    extracted = "extracted"
    matched = "matched"
    exception = "exception"
    pending_approval = "pending_approval"
    approved = "approved"
    rejected = "rejected"
    paid = "paid"


class ExceptionType(StrEnum):
    price_mismatch = "price_mismatch"
    qty_mismatch = "qty_mismatch"
    no_po = "no_po"
    no_receipt = "no_receipt"
    duplicate = "duplicate"
    anomaly = "anomaly"
    zatca_invalid = "zatca_invalid"
    currency_mismatch = "currency_mismatch"
    credit_note_invalid = "credit_note_invalid"


class DocType(StrEnum):
    invoice = "invoice"
    credit_note = "credit_note"


class ExceptionStatus(StrEnum):
    open = "open"
    resolved = "resolved"
    dismissed = "dismissed"


class Severity(StrEnum):
    low = "low"
    medium = "medium"
    high = "high"


class RiskLevel(StrEnum):
    low = "low"
    medium = "medium"
    high = "high"


class _Row(BaseModel):
    model_config = ConfigDict(extra="ignore")


class Profile(_Row):
    id: UUID
    full_name: str | None = None
    role: Role
    preferred_lang: str = "en"


class PurchaseOrder(_Row):
    id: UUID
    po_number: str
    vendor_id: UUID | None = None
    currency: str = "SAR"


class PoLine(_Row):
    id: UUID
    po_id: UUID
    sku: str | None = None
    description: str | None = None
    qty: Qty
    unit_price: Money


class VendorRef(_Row):
    name: str
    name_ar: str | None = None


class Vendor(_Row):
    id: UUID
    name: str
    name_ar: str | None = None
    vat_number: str | None = None
    cr_number: str | None = None
    iban: str | None = None


class InvoiceLine(_Row):
    id: UUID | None = None
    invoice_id: UUID | None = None
    po_line_id: UUID | None = None
    sku: str | None = None
    description: str | None = None
    qty: OptQty = None
    unit_price: OptMoney = None
    line_total: OptMoney = None


class Invoice(_Row):
    id: UUID
    status: InvoiceStatus
    vendor_id: UUID | None = None
    po_id: UUID | None = None
    invoice_number: str | None = None
    issue_date: date | None = None
    currency: str | None = "SAR"
    subtotal: OptMoney = None
    vat_amount: OptMoney = None
    total: OptMoney = None
    total_sar: OptMoney = None  # filled by DB trigger from exchange_rates; never compute in Python
    exchange_rate: OptMoney = None
    doc_type: DocType = DocType.invoice
    related_invoice_id: UUID | None = None
    related_invoice_number: str | None = None
    auto_approved: bool | None = None
    po_number: str | None = None
    iban: str | None = None
    file_path: str | None = None
    created_by: UUID | None = None
    assigned_to: UUID | None = None
    approved_at: datetime | None = None
    created_at: datetime | None = None
    raw_ocr_text: str | None = None
    vendors: VendorRef | None = None

    def vendor_label(self, lang: str) -> str:
        if self.vendors is None:
            return "-"
        return (self.vendors.name_ar if lang == "ar" and self.vendors.name_ar else self.vendors.name)


class ExchangeRate(_Row):
    currency: str
    rate_to_sar: Money
    note: str | None = None
    updated_at: datetime | None = None


class VendorRiskRow(_Row):
    """Row from v_vendor_risk_scored (score is computed in SQL — do not recalculate)."""

    vendor_id: UUID | None = None
    id: UUID | None = None  # some views expose vendors.id
    name: str
    name_ar: str | None = None
    invoice_count: int = 0
    net_spend_sar: Money = Decimal("0.00")
    exception_rate_pct: Decimal | None = None
    open_exceptions: int = 0
    duplicate_flags: int = 0
    iban_changes: int = 0
    risk_score: Decimal = Decimal("0")
    risk_level: RiskLevel = RiskLevel.low

    def resolved_id(self) -> UUID:
        vid = self.vendor_id or self.id
        if vid is None:
            raise ValueError("vendor risk row has no id")
        return vid

    def label(self, lang: str) -> str:
        if lang == "ar" and self.name_ar:
            return self.name_ar
        return self.name


class VendorMonthlySpend(_Row):
    vendor_id: UUID
    month: str | date | datetime
    net_spend_sar: Money = Decimal("0.00")


class VendorIbanHistory(_Row):
    vendor_id: UUID
    iban: str | None = None
    matches_master: bool = True
    first_seen: datetime | None = None
    last_seen: datetime | None = None
    seen_at: datetime | None = None
    invoice_id: UUID | None = None
    invoice_number: str | None = None


class ExceptionRow(_Row):
    id: UUID
    invoice_id: UUID
    type: ExceptionType
    severity: Severity
    status: ExceptionStatus
    message_en: str | None = None
    message_ar: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)
    resolution_note: str | None = None
    created_at: datetime | None = None

    def message(self, lang: str) -> str:
        text = self.message_ar if lang == "ar" else self.message_en
        return text or self.message_en or self.message_ar or ""


class MatchResult(_Row):
    status: str
    details: list[dict[str, Any]] = Field(default_factory=list)


class AuditRow(_Row):
    id: int
    at: datetime
    actor_id: UUID | None = None
    action: str
    entity: str
    entity_id: UUID | None = None
    before_data: dict[str, Any] | None = None
    after_data: dict[str, Any] | None = None


class Kpis(_Row):
    processed: int = 0
    auto_matched_pct: Decimal | None = None
    in_queue: int = 0
    avg_hours_to_approve: Decimal | None = None
    money_flagged: Money = Decimal("0.00")
    auto_approved_count: int = 0

    @classmethod
    def from_row(cls, row: dict[str, Any] | None) -> Kpis:
        row = row or {}
        clean = {
            k: (to_decimal(v) if k in {"auto_matched_pct", "avg_hours_to_approve"} and v is not None else v)
            for k, v in row.items()
        }
        clean["money_flagged"] = clean.get("money_flagged") or 0
        clean["auto_approved_count"] = int(clean.get("auto_approved_count") or 0)
        return cls.model_validate(clean)

    @property
    def touchless_rate_pct(self) -> Decimal | None:
        """auto_approved_count / processed as a percentage; None when nothing processed."""
        if self.processed <= 0:
            return None
        return (Decimal(self.auto_approved_count) * Decimal(100) / Decimal(self.processed)).quantize(
            Decimal("0.01")
        )


class ExceptionStat(_Row):
    type: ExceptionType
    total: int
    open: int


class Consent(_Row):
    id: UUID
    purpose: str
    policy_version: str = "v1"
    granted_at: datetime
    withdrawn_at: datetime | None = None


class DataRequest(_Row):
    id: UUID
    type: str
    status: str
    created_at: datetime
    due_at: datetime


class RouteOutcome(_Row):
    status: InvoiceStatus
    role: Role | None = None
    assigned_to: UUID | None = None
    auto_approved: bool = False


class PipelineResult(BaseModel):
    match_status: str
    match_issues: int = 0
    duplicates: int = 0
    anomalies: int = 0
    zatca_issues: int = 0
    currency_issues: int = 0
    credit_note_issues: int = 0
    route: RouteOutcome
    doc_type: DocType = DocType.invoice

    @property
    def total_flags(self) -> int:
        return (
            self.match_issues
            + self.duplicates
            + self.anomalies
            + self.zatca_issues
            + self.currency_issues
            + self.credit_note_issues
        )

    @property
    def needs_attention(self) -> bool:
        return self.route.status == InvoiceStatus.exception

    @property
    def was_auto_approved(self) -> bool:
        return bool(self.route.auto_approved)


class ExtractedLine(BaseModel):
    sku: str | None = None
    description: str | None = None
    qty: OptQty = None
    unit_price: OptMoney = None
    line_total: OptMoney = None


class ExtractedInvoice(BaseModel):
    vendor_vat: str | None = None
    vendor_name: str | None = None
    invoice_number: str | None = None
    issue_date: date | None = None
    currency: str = "SAR"
    subtotal: OptMoney = None
    vat_amount: OptMoney = None
    total: OptMoney = None
    po_number: str | None = None
    iban: str | None = None
    doc_type: DocType = DocType.invoice
    related_invoice_number: str | None = None
    lines: list[ExtractedLine] = Field(default_factory=list)
    confidence: dict[str, float] = Field(default_factory=dict)
