"""Three-way matching orchestration (Prompt 4).

Decision logic lives in the SQL function ``public.match_invoice``: price tolerance, the
quantity rules (cumulative over prior invoices), receipts, exception creation and the
invoice status. This module:

  1. finds the PO by number, or, when that fails, by vendor + fuzzy line match (rapidfuzz);
  2. calls ``match_invoice`` through the user's session;
  3. reads the stored per-line results and open exceptions back as typed models.

Nothing here re-implements the price or quantity rules.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from statistics import fmean
from typing import Any, Literal, Protocol
from uuid import UUID

from rapidfuzz import fuzz

from ledgerlens.models import (
    ExceptionRow,
    ExceptionStatus,
    ExceptionType,
    Invoice,
    InvoiceLine,
    MatchResult,
    PoLine,
    PurchaseOrder,
)
from ledgerlens.money import money, to_decimal

from ..schemas import Comparison, LineMatch, MatchReport, PoLookupInfo
from . import text_norm

MATCH_EXCEPTION_TYPES = {
    ExceptionType.price_mismatch,
    ExceptionType.qty_mismatch,
    ExceptionType.no_po,
    ExceptionType.no_receipt,
}

# Fuzzy PO lookup thresholds (0-100 scale, rapidfuzz token_set_ratio)
LINE_MIN_SCORE = 85.0  # an invoice line "matches" a PO line at or above this
COVERAGE_MIN = 0.8  # share of invoice lines that must match a PO
ACCEPT_SCORE = 90.0  # mean score a candidate needs before its number is written back
AMBIGUITY_MARGIN = 5.0  # top two candidates must differ by at least this
SKU_CONFLICT_CAP = 60.0  # two different SKUs can never look like a match

_QTY_ISSUES = {"qty_mismatch", "no_receipt"}


class MatchRepo(Protocol):
    def get_invoice(self, invoice_id: UUID) -> Invoice: ...
    def invoice_lines(self, invoice_id: UUID) -> list[InvoiceLine]: ...
    def find_po_by_number(self, po_number: str) -> PurchaseOrder | None: ...
    def purchase_orders_for_vendor(self, vendor_id: UUID) -> list[PurchaseOrder]: ...
    def po_lines_for(self, po_ids: list[UUID]) -> list[PoLine]: ...
    def set_invoice_po(self, invoice_id: UUID, po_number: str) -> None: ...
    def match_invoice(self, invoice_id: UUID) -> dict[str, Any]: ...
    def latest_match(self, invoice_id: UUID) -> MatchResult | None: ...
    def exceptions_for(self, invoice_id: UUID) -> list[ExceptionRow]: ...


# ---- fuzzy PO lookup --------------------------------------------------------------


@dataclass(frozen=True)
class PoCandidate:
    po_id: UUID
    po_number: str
    score: float
    coverage: float


def _sku(value: str | None) -> str:
    return text_norm.clean(value or "").strip().upper()


def _text(line: InvoiceLine | PoLine) -> str:
    return text_norm.fold(text_norm.clean(f"{line.sku or ''} {line.description or ''}")).lower().strip()


def score_line(inv: InvoiceLine, po: PoLine) -> float:
    """0-100 similarity of one invoice line to one PO line."""
    a_sku, b_sku = _sku(inv.sku), _sku(po.sku)
    if a_sku and b_sku:
        if a_sku == b_sku:
            return 100.0
        cap = SKU_CONFLICT_CAP  # e.g. LAP-01 vs LAP-02 share words but are different items
    else:
        cap = 100.0
    a, b = _text(inv), _text(po)
    if not a or not b:
        return 0.0
    return min(cap, float(fuzz.token_set_ratio(a, b)))


def rank_candidates(
    lines: list[InvoiceLine],
    pos: list[PurchaseOrder],
    po_lines: dict[UUID, list[PoLine]],
) -> list[PoCandidate]:
    if not lines:
        return []
    ranked: list[PoCandidate] = []
    for po in pos:
        candidates = po_lines.get(po.id, [])
        if not candidates:
            continue
        best = [max(score_line(il, pl) for pl in candidates) for il in lines]
        coverage = sum(s >= LINE_MIN_SCORE for s in best) / len(lines)
        score = fmean(best)
        if coverage >= COVERAGE_MIN and score >= LINE_MIN_SCORE:
            ranked.append(PoCandidate(po.id, po.po_number, round(score, 1), round(coverage, 2)))
    return sorted(ranked, key=lambda c: (c.score, c.coverage), reverse=True)


def choose_candidate(cands: list[PoCandidate]) -> tuple[PoCandidate | None, str]:
    if not cands:
        return None, "no_candidate"
    if len(cands) > 1 and cands[0].score - cands[1].score < AMBIGUITY_MARGIN:
        return None, "ambiguous"
    if cands[0].score < ACCEPT_SCORE:
        return None, "low_score"
    return cands[0], "ok"


@dataclass(frozen=True)
class PoLookup:
    po_id: UUID | None
    po_number: str | None
    found_by: Literal["po_number", "fuzzy", "none"]
    score: float | None = None
    reason: str = "ok"

    def info(self) -> PoLookupInfo:
        return PoLookupInfo(
            found_by=self.found_by, po_number=self.po_number, score=self.score, reason=self.reason
        )


def find_purchase_order(repo: MatchRepo, invoice: Invoice, lines: list[InvoiceLine]) -> PoLookup:
    if invoice.po_number:
        po = repo.find_po_by_number(invoice.po_number)
        if po is not None:
            return PoLookup(po.id, po.po_number, "po_number")
    if not lines:
        return PoLookup(None, None, "none", reason="no_lines")
    if invoice.vendor_id is None:
        return PoLookup(None, None, "none", reason="no_vendor")

    pos = repo.purchase_orders_for_vendor(invoice.vendor_id)
    grouped: dict[UUID, list[PoLine]] = {}
    for pl in repo.po_lines_for([p.id for p in pos]) if pos else []:
        grouped.setdefault(pl.po_id, []).append(pl)

    chosen, reason = choose_candidate(rank_candidates(lines, pos, grouped))
    if chosen is None:
        return PoLookup(None, None, "none", reason=reason)
    return PoLookup(chosen.po_id, chosen.po_number, "fuzzy", chosen.score)


# ---- reading match_results back -----------------------------------------------------


def _pct2(value: Any) -> Decimal:
    return to_decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _pct(variance: Decimal, expected: Decimal) -> Decimal | None:
    if expected == 0:
        return None
    return _pct2(variance / expected * 100)


def parse_line(detail: dict[str, Any]) -> LineMatch:
    """Map one stored ``match_results.details`` entry to a typed line result.

    The price and quantity verdicts come from SQL (``issues``). For quantity, the
    expected value is what can be invoiced now; variance is just actual minus expected.
    """
    issues = list(detail.get("issues") or [])
    if "not_on_po" in issues or "po_price" not in detail:
        return LineMatch(sku=detail.get("sku"), issues=issues, not_on_po=True)

    price = Comparison(
        expected=money(detail["po_price"]),
        actual=money(detail["invoice_price"]),
        variance=money(detail["price_variance"]),
        variance_pct=_pct2(detail["price_variance_pct"]),
        allowed=money(detail["allowed_price_variance"]) if detail.get("allowed_price_variance") is not None else None,
        ok="price_mismatch" not in issues,
    )
    expected_qty = to_decimal(detail["invoiceable_qty"])
    actual_qty = to_decimal(detail["invoice_qty"])
    variance_qty = actual_qty - expected_qty
    quantity = Comparison(
        expected=expected_qty,
        actual=actual_qty,
        variance=variance_qty,
        variance_pct=_pct(variance_qty, expected_qty),
        ok=not (set(issues) & _QTY_ISSUES),
    )
    return LineMatch(
        sku=detail.get("sku"),
        issues=issues,
        price=price,
        quantity=quantity,
        po_qty=detail.get("po_qty"),
        received_qty=detail.get("received_qty"),
        prior_invoiced_qty=detail.get("prior_invoiced_qty"),
        invoice_qty=detail.get("invoice_qty"),
    )


# ---- orchestration -------------------------------------------------------------------


def run_match(repo: MatchRepo, invoice_id: UUID) -> MatchReport:
    invoice = repo.get_invoice(invoice_id)
    lines = repo.invoice_lines(invoice_id)

    lookup = find_purchase_order(repo, invoice, lines)
    if lookup.found_by == "fuzzy" and lookup.po_number:
        repo.set_invoice_po(invoice_id, lookup.po_number)  # reviewers see it on the invoice

    summary = repo.match_invoice(invoice_id)  # SQL: decisions, match_results, exceptions, status

    stored = repo.latest_match(invoice_id)
    line_results = [parse_line(d) for d in (stored.details if stored else [])]
    open_match = [
        e
        for e in repo.exceptions_for(invoice_id)
        if e.status == ExceptionStatus.open and e.type in MATCH_EXCEPTION_TYPES
    ]
    refreshed = repo.get_invoice(invoice_id)
    return MatchReport(
        invoice_id=invoice_id,
        status=refreshed.status,
        match_status=str(summary.get("status", "unknown")),
        po=lookup.info(),
        lines=line_results,
        exceptions=open_match,
        issues=int(summary.get("issues", 0) or 0),
    )
