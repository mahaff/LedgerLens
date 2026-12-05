"""Data access via supabase-py ``table``/``rpc`` using the signed-in user's session.

All business logic (matching, duplicates, anomalies, ZATCA checks, routing, approval,
audit) lives in the existing database functions and triggers. This module only calls
them and parses the results into typed models. RLS decides what each role may do.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any
from uuid import UUID

from postgrest.exceptions import APIError

from .models import (
    AuditRow,
    Consent,
    DataRequest,
    ExchangeRate,
    ExceptionRow,
    ExceptionStat,
    ExtractedInvoice,
    Invoice,
    InvoiceLine,
    Kpis,
    MatchResult,
    PoLine,
    Profile,
    PurchaseOrder,
    RouteOutcome,
    Vendor,
    VendorIbanHistory,
    VendorMonthlySpend,
    VendorRiskRow,
)
from .money import to_wire

LIST_COLUMNS = (
    "id,status,doc_type,invoice_number,issue_date,currency,subtotal,vat_amount,total,"
    "total_sar,exchange_rate,po_number,related_invoice_id,related_invoice_number,"
    "vendor_id,assigned_to,created_by,created_at,approved_at,auto_approved,vendors(name,name_ar)"
)
DETAIL_COLUMNS = "*,vendors(name,name_ar)"


class RepoError(RuntimeError):
    def __init__(self, op: str, message: str, code: str | None = None) -> None:
        super().__init__(f"{op}: {message}")
        self.op = op
        self.message = message
        self.code = code  # PostgREST / Postgres error code, e.g. PGRST116 (no rows)


def _exec(op: str, builder: Any) -> Any:
    try:
        return builder.execute().data
    except APIError as exc:
        raise RepoError(op, exc.message or str(exc), exc.code) from exc


def build_invoice_payload(
    ex: ExtractedInvoice,
    *,
    user_id: UUID,
    vendor_id: UUID | None,
    file_path: str | None,
    content_hash: str,
    raw_text: str,
) -> dict[str, Any]:
    """Row for ``invoices``. Numerics go over the wire as strings, never floats."""
    return {
        "created_by": str(user_id),
        "vendor_id": str(vendor_id) if vendor_id else None,
        "file_path": file_path,
        "invoice_number": ex.invoice_number,
        "issue_date": ex.issue_date.isoformat() if ex.issue_date else None,
        "currency": ex.currency or "SAR",
        "doc_type": ex.doc_type.value if hasattr(ex.doc_type, "value") else (ex.doc_type or "invoice"),
        "related_invoice_number": ex.related_invoice_number,
        # total_sar / exchange_rate are filled by a DB trigger — never send computed SAR from Python
        "subtotal": to_wire(ex.subtotal),
        "vat_amount": to_wire(ex.vat_amount),
        "total": to_wire(ex.total),
        "po_number": ex.po_number,
        "iban": ex.iban,
        "raw_ocr_text": raw_text,
        "extracted_json": ex.model_dump(mode="json"),
        "confidence": ex.confidence,
        "content_hash": content_hash,
    }


def build_line_payloads(ex: ExtractedInvoice, invoice_id: str) -> list[dict[str, Any]]:
    return [
        {
            "invoice_id": invoice_id,
            "sku": ln.sku,
            "description": ln.description,
            "qty": to_wire(ln.qty),
            "unit_price": to_wire(ln.unit_price),
            "line_total": to_wire(ln.line_total),
        }
        for ln in ex.lines
    ]


class Repo:
    def __init__(self, client: Any) -> None:
        self.c = client

    # ---- generic rpc -------------------------------------------------------
    def rpc(self, fn: str, **params: Any) -> Any:
        try:
            return self.c.rpc(fn, params).execute().data
        except APIError as exc:
            raise RepoError(fn, exc.message or str(exc), exc.code) from exc

    # ---- identity / settings ----------------------------------------------
    def me(self, user_id: str) -> Profile:
        row = _exec("profiles", self.c.table("profiles").select("*").eq("id", user_id).single())
        return Profile.model_validate(row)

    def setting(self, key: str) -> str | None:
        rows = _exec("settings", self.c.table("settings").select("value").eq("key", key))
        return rows[0]["value"] if rows else None

    def set_setting(self, key: str, value: str) -> None:
        _exec(
            "settings",
            self.c.table("settings").upsert({"key": key, "value": value}, on_conflict="key"),
        )

    def auto_approve_policy(self) -> dict[str, str]:
        """Load auto-approve settings; missing keys use safe defaults (policy off)."""
        defaults = {
            "auto_approve_enabled": "false",
            "auto_approve_max_sar": "0",
            "auto_approve_min_history": "0",
        }
        out = dict(defaults)
        for key in defaults:
            val = self.setting(key)
            if val is not None:
                out[key] = val
        return out

    # ---- invoices ----------------------------------------------------------
    def list_invoices(
        self, *, status: str | None = None, assigned_to: UUID | None = None, limit: int = 200
    ) -> list[Invoice]:
        q = self.c.table("invoices").select(LIST_COLUMNS).order("created_at", desc=True).limit(limit)
        if status:
            q = q.eq("status", status)
        if assigned_to:
            q = q.eq("assigned_to", str(assigned_to))
        return [Invoice.model_validate(r) for r in _exec("list_invoices", q)]

    def get_invoice(self, invoice_id: UUID) -> Invoice:
        row = _exec(
            "get_invoice",
            self.c.table("invoices").select(DETAIL_COLUMNS).eq("id", str(invoice_id)).single(),
        )
        return Invoice.model_validate(row)

    def invoice_lines(self, invoice_id: UUID) -> list[InvoiceLine]:
        rows = _exec(
            "invoice_lines",
            self.c.table("invoice_lines").select("*").eq("invoice_id", str(invoice_id)),
        )
        return [InvoiceLine.model_validate(r) for r in rows]

    def latest_match(self, invoice_id: UUID) -> MatchResult | None:
        rows = _exec(
            "match_results",
            self.c.table("match_results")
            .select("status,details")
            .eq("invoice_id", str(invoice_id))
            .order("created_at", desc=True)
            .limit(1),
        )
        return MatchResult.model_validate(rows[0]) if rows else None

    def exceptions_for(self, invoice_id: UUID) -> list[ExceptionRow]:
        rows = _exec(
            "exceptions",
            self.c.table("exceptions")
            .select("*")
            .eq("invoice_id", str(invoice_id))
            .order("created_at"),
        )
        return [ExceptionRow.model_validate(r) for r in rows]

    def find_vendor_by_vat(self, vat: str) -> Vendor | None:
        rows = _exec(
            "vendors", self.c.table("vendors").select("*").eq("vat_number", vat).limit(1)
        )
        return Vendor.model_validate(rows[0]) if rows else None

    def get_vendor(self, vendor_id: UUID) -> Vendor | None:
        rows = _exec("vendors", self.c.table("vendors").select("*").eq("id", str(vendor_id)))
        return Vendor.model_validate(rows[0]) if rows else None

    def upload_file(
        self,
        bucket: str,
        path: str,
        data: bytes,
        content_type: str,
        *,
        exist_ok: bool = False,
    ) -> str:
        try:
            self.c.storage.from_(bucket).upload(
                path, data, {"content-type": content_type, "upsert": "false"}
            )
        except Exception as exc:  # storage3 raises its own exception types
            msg = str(exc)
            # Same content-addressed path already in the bucket — safe to reuse.
            if exist_ok and ("already exists" in msg or "Duplicate" in msg or "409" in msg):
                return path
            raise RepoError("storage_upload", msg) from exc
        return path

    def signed_url(self, bucket: str, path: str, seconds: int = 300) -> str | None:
        try:
            return self.c.storage.from_(bucket).create_signed_url(path, seconds).get("signedURL")
        except Exception:
            return None

    def create_invoice(
        self,
        ex: ExtractedInvoice,
        *,
        user_id: UUID,
        file_path: str | None,
        content_hash: str,
        raw_text: str,
    ) -> Invoice:
        vendor = self.find_vendor_by_vat(ex.vendor_vat) if ex.vendor_vat else None
        payload = build_invoice_payload(
            ex,
            user_id=user_id,
            vendor_id=vendor.id if vendor else None,
            file_path=file_path,
            content_hash=content_hash,
            raw_text=raw_text,
        )
        row = _exec("insert_invoice", self.c.table("invoices").insert(payload))[0]
        invoice_id = row["id"]
        lines = build_line_payloads(ex, invoice_id)
        if lines:
            _exec("insert_lines", self.c.table("invoice_lines").insert(lines))
        # uploaded -> extracted is an allowed transition; audit trigger records it.
        _exec(
            "mark_extracted",
            self.c.table("invoices").update({"status": "extracted"}).eq("id", invoice_id),
        )
        return self.get_invoice(UUID(invoice_id))

    # ---- purchase orders (read; PO lookup for matching) ----------------------
    def find_po_by_number(self, po_number: str) -> PurchaseOrder | None:
        rows = _exec(
            "purchase_orders",
            self.c.table("purchase_orders")
            .select("id,po_number,vendor_id,currency")
            .eq("po_number", po_number)
            .limit(1),
        )
        return PurchaseOrder.model_validate(rows[0]) if rows else None

    def purchase_orders_for_vendor(self, vendor_id: UUID) -> list[PurchaseOrder]:
        rows = _exec(
            "purchase_orders",
            self.c.table("purchase_orders")
            .select("id,po_number,vendor_id,currency")
            .eq("vendor_id", str(vendor_id)),
        )
        return [PurchaseOrder.model_validate(r) for r in rows]

    def po_lines_for(self, po_ids: list[UUID]) -> list[PoLine]:
        if not po_ids:
            return []
        rows = _exec(
            "po_lines",
            self.c.table("po_lines")
            .select("id,po_id,sku,description,qty,unit_price")
            .in_("po_id", [str(i) for i in po_ids]),
        )
        return [PoLine.model_validate(r) for r in rows]

    def set_invoice_po(self, invoice_id: UUID, po_number: str) -> None:
        """Only used when fuzzy matching finds the PO. The audit trigger records it."""
        _exec(
            "invoices",
            self.c.table("invoices").update({"po_number": po_number}).eq("id", str(invoice_id)),
        )

    # ---- pipeline rpcs (logic lives in SQL) ---------------------------------
    def match_invoice(self, invoice_id: UUID) -> dict[str, Any]:
        return self.rpc("match_invoice", p_invoice_id=str(invoice_id)) or {}

    def check_duplicates(self, invoice_id: UUID) -> int:
        return int(self.rpc("check_duplicates", p_invoice_id=str(invoice_id)) or 0)

    def check_anomalies(self, invoice_id: UUID) -> int:
        return int(self.rpc("check_anomalies", p_invoice_id=str(invoice_id)) or 0)

    def zatca_check(self, invoice_id: UUID) -> int:
        return int(self.rpc("zatca_check", p_invoice_id=str(invoice_id)) or 0)

    def check_currency(self, invoice_id: UUID) -> int:
        return int(self.rpc("check_currency", p_invoice_id=str(invoice_id)) or 0)

    def check_credit_note(self, invoice_id: UUID) -> int:
        return int(self.rpc("check_credit_note", p_invoice_id=str(invoice_id)) or 0)

    def route_invoice(self, invoice_id: UUID) -> RouteOutcome:
        return RouteOutcome.model_validate(self.rpc("route_invoice", p_invoice_id=str(invoice_id)))

    # ---- exchange rates (admin writes; rates are manual) ----------------------
    def list_exchange_rates(self) -> list[ExchangeRate]:
        rows = _exec(
            "exchange_rates",
            self.c.table("exchange_rates").select("*").order("currency"),
        )
        return [ExchangeRate.model_validate(r) for r in rows]

    def upsert_exchange_rate(self, currency: str, rate_to_sar: str, note: str | None = None) -> None:
        payload = {
            "currency": currency.strip().upper(),
            "rate_to_sar": rate_to_sar,
            "note": note,
            "updated_at": "now()",
        }
        _exec(
            "exchange_rates",
            self.c.table("exchange_rates").upsert(payload, on_conflict="currency"),
        )

    # ---- actions -----------------------------------------------------------
    def approve_invoice(self, invoice_id: UUID, note: str | None) -> None:
        self.rpc("approve_invoice", p_invoice_id=str(invoice_id), p_note=note)

    def reject_invoice(self, invoice_id: UUID, note: str) -> None:
        self.rpc("reject_invoice", p_invoice_id=str(invoice_id), p_note=note)

    def resolve_exception(self, exception_id: UUID, note: str) -> dict[str, Any]:
        return self.rpc("resolve_exception", p_exception_id=str(exception_id), p_note=note) or {}

    def add_to_chain(self, invoice_id: UUID, invoice_hash: str, qr: str) -> dict[str, Any]:
        return self.rpc(
            "add_to_chain", p_invoice_id=str(invoice_id), p_invoice_hash=invoice_hash, p_qr=qr
        )

    def chain_for(self, invoice_id: UUID) -> dict[str, Any] | None:
        rows = _exec(
            "zatca_chain",
            self.c.table("zatca_invoice_chain").select("*").eq("invoice_id", str(invoice_id)),
        )
        return rows[0] if rows else None

    def verify_chain(self) -> list[dict[str, Any]]:
        return self.rpc("verify_chain") or []

    def log_invoice_view(self, invoice_id: UUID, purpose: str = "review") -> None:
        self.rpc("log_invoice_view", p_invoice_id=str(invoice_id), p_purpose=purpose)

    def log_event(self, action: str, entity: str, entity_id: UUID, data: dict[str, Any]) -> bool:
        """Extra audit_log row via public.log_event (optional SQL). Row triggers always run.

        Returns False when the function is not installed or the call is refused.
        """
        try:
            self.rpc(
                "log_event",
                p_action=action,
                p_entity=entity,
                p_entity_id=str(entity_id),
                p_data=data,
            )
        except RepoError:
            return False
        return True

    # ---- dashboard ---------------------------------------------------------
    def kpis(self) -> Kpis:
        rows = _exec("v_kpis", self.c.table("v_kpis").select("*"))
        return Kpis.from_row(rows[0] if rows else None)

    def exceptions_by_type(self) -> list[ExceptionStat]:
        rows = _exec("v_exceptions_by_type", self.c.table("v_exceptions_by_type").select("*"))
        return [ExceptionStat.model_validate(r) for r in rows]

    # ---- vendor risk (read-only views; score lives in SQL) --------------------
    def vendor_risk_scored(self) -> list[VendorRiskRow]:
        rows = _exec(
            "v_vendor_risk_scored",
            self.c.table("v_vendor_risk_scored").select("*").order("risk_score", desc=True),
        )
        return [VendorRiskRow.model_validate(r) for r in rows]

    def vendor_monthly_spend(self, vendor_id: UUID) -> list[VendorMonthlySpend]:
        rows = _exec(
            "v_vendor_monthly_spend",
            self.c.table("v_vendor_monthly_spend")
            .select("*")
            .eq("vendor_id", str(vendor_id))
            .order("month"),
        )
        return [VendorMonthlySpend.model_validate(r) for r in rows]

    def vendor_iban_history(self, vendor_id: UUID) -> list[VendorIbanHistory]:
        rows = _exec(
            "v_vendor_iban_history",
            self.c.table("v_vendor_iban_history").select("*").eq("vendor_id", str(vendor_id)),
        )
        items = [VendorIbanHistory.model_validate(r) for r in rows]
        items.sort(
            key=lambda r: r.last_seen or r.seen_at or r.first_seen or datetime.min,
            reverse=True,
        )
        return items

    def invoices_for_vendor(self, vendor_id: UUID, limit: int = 25) -> list[Invoice]:
        rows = _exec(
            "invoices_for_vendor",
            self.c.table("invoices")
            .select(LIST_COLUMNS)
            .eq("vendor_id", str(vendor_id))
            .order("created_at", desc=True)
            .limit(limit),
        )
        return [Invoice.model_validate(r) for r in rows]

    def exceptions_for_vendor(self, vendor_id: UUID) -> list[ExceptionRow]:
        inv_ids = [
            str(i.id)
            for i in self.invoices_for_vendor(vendor_id, limit=500)
        ]
        if not inv_ids:
            return []
        rows = _exec(
            "exceptions_for_vendor",
            self.c.table("exceptions")
            .select("*")
            .in_("invoice_id", inv_ids)
            .order("created_at", desc=True),
        )
        return [ExceptionRow.model_validate(r) for r in rows]

    def audit_log(self, entity: str | None = None, limit: int = 200) -> list[AuditRow]:
        q = self.c.table("audit_log").select("*").order("id", desc=True).limit(limit)
        if entity:
            q = q.eq("entity", entity)
        return [AuditRow.model_validate(r) for r in _exec("audit_log", q)]

    def audit_for_invoice(self, invoice_id: UUID, limit: int = 100) -> list[AuditRow]:
        rows = _exec(
            "audit_for_invoice",
            self.c.table("audit_log")
            .select("*")
            .eq("entity", "invoice")
            .eq("entity_id", str(invoice_id))
            .order("id", desc=True)
            .limit(limit),
        )
        return [AuditRow.model_validate(r) for r in rows]

    # ---- PDPL --------------------------------------------------------------
    def has_consent(self, purpose: str) -> bool:
        return bool(self.rpc("has_consent", p_purpose=purpose))

    def consents(self) -> list[Consent]:
        rows = _exec("consents", self.c.table("consents").select("*").order("granted_at"))
        return [Consent.model_validate(r) for r in rows]

    def grant_consent(self, user_id: UUID, purpose: str) -> None:
        _exec(
            "consents",
            self.c.table("consents").insert({"user_id": str(user_id), "purpose": purpose}),
        )

    def withdraw_consent(self, consent_id: UUID) -> None:
        _exec(
            "consents",
            self.c.table("consents")
            .update({"withdrawn_at": "now()"})
            .eq("id", str(consent_id))
            .is_("withdrawn_at", "null"),
        )

    def data_requests(self) -> list[DataRequest]:
        rows = _exec(
            "data_requests", self.c.table("data_requests").select("*").order("created_at", desc=True)
        )
        return [DataRequest.model_validate(r) for r in rows]

    def create_data_request(self, user_id: UUID, kind: str) -> None:
        _exec(
            "data_requests",
            self.c.table("data_requests").insert({"user_id": str(user_id), "type": kind}),
        )

    def export_my_data(self) -> dict[str, Any]:
        return self.rpc("export_my_data") or {}

    def purge_expired(self) -> dict[str, Any]:
        return self.rpc("purge_expired") or {}


def safe_filename(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "_", name)[:80] or "invoice"
