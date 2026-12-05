"""Three-way matching tests (Prompt 4).

The SQL rules are exercised by the SQL scenario script (run in the Supabase SQL Editor).
These tests cover the Python side with a fake repo whose ``match_invoice`` returns the
``match_results`` details the SQL produces for each scenario.
"""

from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from postgrest.exceptions import APIError

from backend.app.deps import Principal, get_principal
from backend.app.main import app
from backend.app.services import matching as m
from backend.app.services.matching import (
    LINE_MIN_SCORE,
    choose_candidate,
    find_purchase_order,
    parse_line,
    rank_candidates,
    run_match,
    score_line,
)
from ledgerlens.config import AppConfig
from ledgerlens.models import (
    ExceptionRow,
    Invoice,
    InvoiceLine,
    MatchResult,
    PoLine,
    Profile,
    PurchaseOrder,
    Role,
)
from ledgerlens.repo import Repo, RepoError

D = Decimal
VENDOR = uuid4()
OTHER_VENDOR = uuid4()
PO_ID = uuid4()
INV_ID = uuid4()
CFG = AppConfig(supabase_url="http://localhost", supabase_anon_key="synthetic")


# ---- fixtures -----------------------------------------------------------------------


def po(po_id=PO_ID, number="PO-1001", vendor=VENDOR):
    return PurchaseOrder(id=po_id, po_number=number, vendor_id=vendor)


def po_line(sku="LAP-01", desc="Laptop", qty="10", price="3000.00", po_id=PO_ID):
    return PoLine(id=uuid4(), po_id=po_id, sku=sku, description=desc, qty=qty, unit_price=price)


def inv_line(sku="LAP-01", desc="Laptop", qty="10", price="3000.00"):
    return InvoiceLine(id=uuid4(), invoice_id=INV_ID, sku=sku, description=desc, qty=qty, unit_price=price)


def invoice(po_number="PO-1001", vendor=VENDOR, status="extracted"):
    return Invoice(id=INV_ID, status=status, vendor_id=vendor, po_number=po_number, issue_date=date(2026, 11, 25))


def exc(kind, msg="x"):
    return ExceptionRow(
        id=uuid4(), invoice_id=INV_ID, type=kind, severity="high", status="open", message_en=msg
    )


def sql_line(sku="LAP-01", *, po_price, inv_price, po_qty, received, prior, inv_qty, invoiceable, issues):
    """The details object match_invoice writes for one line (values as the SQL computes them)."""
    variance = D(str(inv_price)) - D(str(po_price))
    pct = (variance / D(str(po_price)) * 100).quantize(D("0.01")) if po_price else D("0")
    return {
        "sku": sku,
        "po_price": po_price,
        "invoice_price": inv_price,
        "price_variance": float(variance),
        "price_variance_pct": float(pct),
        "allowed_price_variance": max(D(str(po_price)) * D("0.02"), D("5")),
        "po_qty": po_qty,
        "received_qty": received,
        "prior_invoiced_qty": prior,
        "invoice_qty": inv_qty,
        "invoiceable_qty": invoiceable,
        "issues": issues,
    }


class FakeRepo:
    """In-memory stand-in for the parts of Repo that matching uses."""

    def __init__(
        self,
        inv: Invoice,
        lines: list[InvoiceLine],
        pos: list[PurchaseOrder] | None = None,
        po_lines: list[PoLine] | None = None,
        details: list[dict] | None = None,
        sql_result: dict | None = None,
        exceptions: list[ExceptionRow] | None = None,
    ):
        self.invoice = inv
        self._lines = lines
        self.pos = pos or []
        self._po_lines = po_lines or []
        self.details = details or []
        self.sql_result = sql_result or {"status": "matched", "issues": 0}
        self._excs = exceptions or []
        self.set_po_calls: list[str] = []
        self.match_calls = 0

    def get_invoice(self, invoice_id):
        return self.invoice

    def invoice_lines(self, invoice_id):
        return self._lines

    def find_po_by_number(self, po_number):
        return next((p for p in self.pos if p.po_number == po_number), None)

    def purchase_orders_for_vendor(self, vendor_id):
        return [p for p in self.pos if p.vendor_id == vendor_id]

    def po_lines_for(self, po_ids):
        return [pl for pl in self._po_lines if pl.po_id in po_ids]

    def set_invoice_po(self, invoice_id, po_number):
        self.set_po_calls.append(po_number)
        self.invoice = self.invoice.model_copy(update={"po_number": po_number})

    def match_invoice(self, invoice_id):
        self.match_calls += 1
        status = "matched" if self.sql_result["status"] == "matched" else "exception"
        self.invoice = self.invoice.model_copy(update={"status": status})
        return self.sql_result

    def latest_match(self, invoice_id):
        return MatchResult(status="matched", details=self.details)

    def exceptions_for(self, invoice_id):
        return self._excs


# ---- exact match, price, quantity, receipt scenarios -----------------------------------


def run_scenario(**kw):
    repo = FakeRepo(
        inv=kw.pop("inv", invoice()),
        lines=kw.pop("lines", [inv_line(qty=kw.get("qty", "10"), price=kw.get("price", "3000.00"))]),
        pos=[po()],
        po_lines=[po_line()],
        **{k: v for k, v in kw.items() if k in {"details", "sql_result", "exceptions"}},
    )
    return repo, run_match(repo, INV_ID)


def test_exact_match_has_no_issues_and_matched_status():
    repo, report = run_scenario(
        details=[sql_line(po_price="3000.00", inv_price="3000.00", po_qty="10", received="10", prior="0", inv_qty="10", invoiceable="10", issues=[])],
        sql_result={"status": "matched", "issues": 0},
    )
    line = report.lines[0]
    assert report.match_status == "matched" and report.issues == 0 and report.exceptions == []
    assert line.issues == [] and line.price.ok and line.quantity.ok
    assert line.price.variance == D("0.00") and line.price.variance_pct == D("0.00")
    assert line.quantity.expected == D("10") and line.quantity.variance == D("0")
    assert report.status == "matched"


def test_price_mismatch_12_percent_is_reported_with_variance():
    repo, report = run_scenario(
        lines=[inv_line(price="3360.00")],
        details=[sql_line(po_price="3000.00", inv_price="3360.00", po_qty="10", received="10", prior="0", inv_qty="10", invoiceable="10", issues=["price_mismatch"])],
        sql_result={"status": "mismatch", "issues": 1},
        exceptions=[exc(m.ExceptionType.price_mismatch, "Price differs")],
    )
    line = report.lines[0]
    assert "price_mismatch" in line.issues and not line.price.ok
    assert line.price.expected == D("3000.00") and line.price.actual == D("3360.00")
    assert line.price.variance == D("360.00") and line.price.variance_pct == D("12.00")
    assert [e.type for e in report.exceptions] == [m.ExceptionType.price_mismatch]
    assert report.status == "exception"


def test_price_within_tolerance_is_not_flagged():
    # 3050 vs 3000: +50 SAR (1.67%), allowed = max(2% of 3000 = 60, 5 SAR) = 60
    _, report = run_scenario(
        lines=[inv_line(price="3050.00")],
        details=[sql_line(po_price="3000.00", inv_price="3050.00", po_qty="10", received="10", prior="0", inv_qty="10", invoiceable="10", issues=[])],
    )
    assert report.lines[0].price.ok and report.lines[0].price.allowed == D("60.00")
    assert report.match_status == "matched"


def test_over_invoicing_against_prior_invoices_is_a_qty_mismatch():
    # PO 10, received 10, already invoiced 6 earlier, now invoicing 6 -> only 4 invoiceable.
    _, report = run_scenario(
        lines=[inv_line(qty="6")],
        details=[sql_line(po_price="3000.00", inv_price="3000.00", po_qty="10", received="10", prior="6", inv_qty="6", invoiceable="4", issues=["qty_mismatch"])],
        sql_result={"status": "mismatch", "issues": 1},
        exceptions=[exc(m.ExceptionType.qty_mismatch)],
    )
    q = report.lines[0].quantity
    assert not q.ok and q.expected == D("4") and q.actual == D("6")
    assert q.variance == D("2") and q.variance_pct == D("50.00")
    assert report.lines[0].prior_invoiced_qty == D("6")


def test_no_goods_receipt_is_no_receipt_not_qty_mismatch():
    _, report = run_scenario(
        details=[sql_line(po_price="3000.00", inv_price="3000.00", po_qty="10", received="0", prior="0", inv_qty="10", invoiceable="0", issues=["no_receipt"])],
        sql_result={"status": "mismatch", "issues": 1},
        exceptions=[exc(m.ExceptionType.no_receipt)],
    )
    line = report.lines[0]
    assert line.issues == ["no_receipt"] and not line.quantity.ok
    assert line.quantity.expected == D("0")
    assert [e.type for e in report.exceptions] == [m.ExceptionType.no_receipt]


def test_partial_receipt_invoicing_the_received_part_matches():
    _, report = run_scenario(
        lines=[inv_line(qty="6")],
        details=[sql_line(po_price="3000.00", inv_price="3000.00", po_qty="10", received="6", prior="0", inv_qty="6", invoiceable="6", issues=[])],
    )
    assert report.match_status == "matched" and report.lines[0].quantity.ok


def test_partial_receipt_invoicing_beyond_received_is_flagged():
    _, report = run_scenario(
        lines=[inv_line(qty="10")],
        details=[sql_line(po_price="3000.00", inv_price="3000.00", po_qty="10", received="6", prior="0", inv_qty="10", invoiceable="6", issues=["qty_mismatch"])],
        sql_result={"status": "mismatch", "issues": 1},
        exceptions=[exc(m.ExceptionType.qty_mismatch)],
    )
    q = report.lines[0].quantity
    assert not q.ok and q.expected == D("6") and q.variance == D("4")


def test_line_not_on_po_is_reported_as_such():
    _, report = run_scenario(
        lines=[inv_line(sku="MON-07", desc="Monitor")],
        details=[{"sku": "MON-07", "issues": ["not_on_po"]}],
        sql_result={"status": "mismatch", "issues": 1},
    )
    assert report.lines[0].not_on_po and report.lines[0].price is None


def test_no_po_is_reported_with_exception_and_no_lines():
    repo = FakeRepo(
        inv=invoice(po_number="NOPE-1"),
        lines=[inv_line()],
        pos=[],
        sql_result={"status": "no_po"},
        exceptions=[exc(m.ExceptionType.no_po, "No purchase order found for PO number NOPE-1")],
    )
    report = run_match(repo, INV_ID)
    assert report.match_status == "no_po" and report.po.found_by == "none"
    assert report.po.reason == "no_candidate"
    assert [e.type for e in report.exceptions] == [m.ExceptionType.no_po]
    assert report.lines == []


def test_only_match_exception_types_are_returned():
    _, report = run_scenario(
        details=[sql_line(po_price="3000.00", inv_price="3000.00", po_qty="10", received="10", prior="0", inv_qty="10", invoiceable="10", issues=[])],
        exceptions=[exc(m.ExceptionType.duplicate), exc(m.ExceptionType.anomaly)],
    )
    assert report.exceptions == []


def test_status_is_read_back_after_sql_runs():
    repo, report = run_scenario(sql_result={"status": "mismatch", "issues": 1}, details=[])
    assert repo.match_calls == 1 and report.status == "exception"


# ---- purchase order lookup ----------------------------------------------------------------


def test_po_found_by_number_skips_fuzzy_and_does_not_rewrite_the_invoice():
    repo = FakeRepo(inv=invoice("PO-1001"), lines=[inv_line()], pos=[po()], po_lines=[po_line()])
    run_match(repo, INV_ID)
    assert repo.set_po_calls == []


def test_fuzzy_fallback_finds_po_when_number_is_wrong_and_writes_it_back():
    repo = FakeRepo(
        inv=invoice("PO-9999"),  # typo'd / missing number
        lines=[inv_line(sku="LAP-01", desc="Laptop 14 inch")],
        pos=[po()],
        po_lines=[po_line(sku="LAP-01", desc="Laptop 14 inch")],
    )
    report = run_match(repo, INV_ID)
    assert report.po.found_by == "fuzzy" and report.po.po_number == "PO-1001"
    assert report.po.score == 100.0
    assert repo.set_po_calls == ["PO-1001"]


def test_fuzzy_fallback_tolerates_a_misspelled_description_when_sku_matches():
    pl = po_line(sku="LAP-01", desc="Laptop")
    inv = inv_line(sku="LAP-01", desc="Labtop")
    assert score_line(inv, pl) >= LINE_MIN_SCORE
    lookup = find_purchase_order(
        FakeRepo(inv=invoice(None), lines=[inv], pos=[po()], po_lines=[pl]), invoice(None), [inv]
    )
    assert lookup.found_by == "fuzzy"


def test_sku_conflict_is_not_a_fuzzy_match_even_with_the_same_description():
    # token_set_ratio alone gives ~92 for "LAP-01 Laptop" vs "LAP-02 Laptop"; the SKU cap must stop it.
    assert score_line(inv_line("LAP-02", "Laptop"), po_line("LAP-01", "Laptop")) <= m.SKU_CONFLICT_CAP
    lookup = find_purchase_order(
        FakeRepo(inv=invoice(None), lines=[inv_line("LAP-02", "Laptop")], pos=[po()], po_lines=[po_line("LAP-01", "Laptop")]),
        invoice(None),
        [inv_line("LAP-02", "Laptop")],
    )
    assert lookup.found_by == "none" and lookup.reason == "no_candidate"


def test_fuzzy_only_considers_the_invoice_vendors_purchase_orders():
    other = po(po_id=uuid4(), number="PO-2002", vendor=OTHER_VENDOR)
    repo = FakeRepo(
        inv=invoice(None),
        lines=[inv_line()],
        pos=[other],
        po_lines=[po_line(po_id=other.id)],
    )
    lookup = find_purchase_order(repo, invoice(None), [inv_line()])
    assert lookup.found_by == "none" and lookup.reason == "no_candidate"


def test_ambiguous_identical_pos_are_not_guessed():
    a, b = po(po_id=uuid4(), number="PO-3001"), po(po_id=uuid4(), number="PO-3002")
    repo = FakeRepo(
        inv=invoice(None),
        lines=[inv_line()],
        pos=[a, b],
        po_lines=[po_line(po_id=a.id), po_line(po_id=b.id)],
    )
    lookup = find_purchase_order(repo, invoice(None), [inv_line()])
    assert lookup.found_by == "none" and lookup.reason == "ambiguous"


def test_partial_coverage_below_threshold_is_rejected():
    lines = [inv_line("LAP-01", "Laptop"), inv_line("MON-07", "Monitor"), inv_line("KEY-03", "Keyboard")]
    pls = [po_line("LAP-01", "Laptop")]  # PO only has one of three items
    cands = rank_candidates(lines, [po()], {PO_ID: pls})
    assert cands == []


def test_no_lines_or_no_vendor_short_circuit():
    assert find_purchase_order(FakeRepo(inv=invoice(None), lines=[]), invoice(None), []).reason == "no_lines"
    no_vendor = invoice(None, vendor=None)
    assert find_purchase_order(FakeRepo(inv=no_vendor, lines=[inv_line()]), no_vendor, [inv_line()]).reason == "no_vendor"


def test_choose_candidate_requires_a_clear_winner_and_minimum_score():
    a = m.PoCandidate(uuid4(), "A", 95.0, 1.0)
    b = m.PoCandidate(uuid4(), "B", 94.0, 1.0)
    assert choose_candidate([a, b]) == (None, "ambiguous")
    assert choose_candidate([m.PoCandidate(uuid4(), "C", 88.0, 1.0)]) == (None, "low_score")
    assert choose_candidate([a])[0] is a


# ---- parsing SQL details --------------------------------------------------------------------


def test_parse_line_maps_sql_keys_and_recomputes_only_display_variance():
    line = parse_line(
        sql_line(po_price="3000.00", inv_price="3360.00", po_qty="10", received="10", prior="6", inv_qty="6", invoiceable="4", issues=["price_mismatch", "qty_mismatch"])
    )
    assert line.price.variance_pct == D("12.00") and not line.price.ok
    assert line.quantity.variance == D("2") and not line.quantity.ok
    assert set(line.issues) == {"price_mismatch", "qty_mismatch"}


def test_parse_line_tolerates_a_zero_expected_quantity():
    line = parse_line(sql_line(po_price="3000.00", inv_price="3000.00", po_qty="10", received="0", prior="0", inv_qty="10", invoiceable="0", issues=["no_receipt"]))
    assert line.quantity.variance_pct is None  # no percentage against zero


# ---- SQL-facing repo wiring (no network) ----------------------------------------------------


class _Call:
    def __init__(self, error=None):
        self.error = error

    def execute(self):
        if self.error:
            raise self.error

        class R:
            data = []

        return R()


def test_match_invoice_rpc_error_keeps_its_code(monkeypatch):
    client = type("C", (), {})()
    client.rpc = lambda name, params: _Call(APIError({"message": "Invoice not found", "code": "P0001"}))
    with pytest.raises(RepoError) as info:
        Repo(client).match_invoice(INV_ID)
    assert info.value.code == "P0001" and "Invoice not found" in info.value.message


# ---- endpoint ---------------------------------------------------------------------------------


@pytest.fixture
def api(monkeypatch):
    holder = {}

    def install(role, repo):
        profile = Profile(id=uuid4(), role=role)
        app.dependency_overrides[get_principal] = lambda: Principal(repo=repo, profile=profile, cfg=CFG)
        return TestClient(app)

    yield install
    app.dependency_overrides.clear()


def _ok_repo():
    return FakeRepo(
        inv=invoice(),
        lines=[inv_line()],
        pos=[po()],
        po_lines=[po_line()],
        details=[sql_line(po_price="3000.00", inv_price="3000.00", po_qty="10", received="10", prior="0", inv_qty="10", invoiceable="10", issues=[])],
    )


def test_endpoint_returns_the_match_report(api):
    client = api(Role.ap_clerk, _ok_repo())
    res = client.post(f"/invoices/{INV_ID}/match")
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["match_status"] == "matched" and body["po"]["found_by"] == "po_number"
    assert body["lines"][0]["price"]["variance_pct"] == "0.00"  # money serialized as strings
    assert body["exceptions"] == [] and body["status"] == "matched"


@pytest.mark.parametrize("role", [Role.buyer, Role.warehouse, Role.approver, Role.finance_manager])
def test_only_clerks_and_admins_may_run_matching(api, role):
    repo = _ok_repo()
    res = api(role, repo).post(f"/invoices/{INV_ID}/match")
    assert res.status_code == 403 and res.json()["detail"] == "role_cannot_match"
    assert repo.match_calls == 0


def test_unknown_invoice_is_404(api):
    class Missing(FakeRepo):
        def get_invoice(self, invoice_id):
            raise RepoError("get_invoice", "JSON object requested, multiple (or no) rows returned", "PGRST116")

    res = api(Role.admin, Missing(inv=invoice(), lines=[])).post(f"/invoices/{uuid4()}/match")
    assert res.status_code == 404 and res.json()["detail"] == "invoice_not_found"


def test_database_errors_are_502_with_a_code(api):
    class Broken(FakeRepo):
        def match_invoice(self, invoice_id):
            raise RepoError("match_invoice", "boom", "XX000")

    res = api(Role.ap_clerk, Broken(inv=invoice(), lines=[inv_line()], pos=[po()], po_lines=[po_line()])).post(f"/invoices/{INV_ID}/match")
    assert res.status_code == 502 and res.json()["detail"] == "database_error"


def test_endpoint_is_registered_in_openapi(api):
    paths = TestClient(app).get("/openapi.json").json()["paths"]
    assert "/invoices/{invoice_id}/match" in paths
