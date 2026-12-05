"""Auto-approve routing display and badge labels (mocked; no network/DB)."""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from ledgerlens.i18n import t
from ledgerlens.models import InvoiceStatus, Kpis, Role, RouteOutcome
from ledgerlens.pipeline import run_pipeline
from ledgerlens.models import DocType
from ledgerlens.repo import Repo
from ledgerlens.ui.labels import auto_approved_badge, format_auto_approve_audit, route_outcome_label
from tests.conftest import FakeClient

INV = UUID("55555555-5555-5555-5555-555555555555")


def test_route_invoice_auto_approved_parses_and_skips_role_label():
    client = FakeClient(
        {
            "match_invoice": {"status": "matched", "issues": 0},
            "check_duplicates": 0,
            "check_anomalies": 0,
            "zatca_check": 0,
            "check_currency": 0,
            "route_invoice": {
                "status": "approved",
                "role": None,
                "assigned_to": None,
                "auto_approved": True,
            },
        }
    )
    res = run_pipeline(Repo(client), INV, doc_type=DocType.invoice)
    assert res.route.auto_approved is True
    assert res.was_auto_approved
    assert res.route.status is InvoiceStatus.approved
    assert res.route.role is None
    assert route_outcome_label(res.route, "en") == t("upload.auto_approved_route", "en")
    assert route_outcome_label(res.route, "ar") == t("upload.auto_approved_route", "ar")
    assert "approver" not in route_outcome_label(res.route, "en").lower()


def test_route_invoice_normal_pending_shows_status_not_policy():
    client = FakeClient(
        {
            "match_invoice": {"status": "matched", "issues": 0},
            "check_duplicates": 0,
            "check_anomalies": 0,
            "zatca_check": 0,
            "check_currency": 0,
            "route_invoice": {
                "status": "pending_approval",
                "role": "approver",
                "assigned_to": None,
                "auto_approved": False,
            },
        }
    )
    res = run_pipeline(Repo(client), INV, doc_type=DocType.invoice)
    assert res.route.auto_approved is False
    assert not res.was_auto_approved
    assert res.route.role is Role.approver
    assert route_outcome_label(res.route, "en") == t("status.pending_approval", "en")
    assert route_outcome_label(res.route, "ar") == t("status.pending_approval", "ar")


def test_auto_approved_badge_en_and_ar():
    en = auto_approved_badge("en")
    ar = auto_approved_badge("ar")
    assert ":material/verified:" in en
    assert t("detail.auto_approved", "en") in en
    assert ":material/verified:" in ar
    assert t("detail.auto_approved", "ar") in ar
    assert en != ar


def test_auto_approve_audit_format_shows_policy_values():
    text = format_auto_approve_audit(
        {
            "amount_sar": "250.00",
            "limit_sar": "1000.00",
            "vendor_history": 12,
            "vendor_risk": "low",
        },
        "en",
    )
    assert "250.00" in text and "1000.00" in text and "12" in text and "low" in text
    ar = format_auto_approve_audit(
        {
            "amount_sar": "250.00",
            "limit_sar": "1000.00",
            "vendor_history": 12,
            "vendor_risk": "low",
        },
        "ar",
    )
    assert "250.00" in ar and "1000.00" in ar


def test_touchless_rate_from_kpis():
    k = Kpis(processed=10, auto_approved_count=4)
    assert k.touchless_rate_pct == Decimal("40.00")
    assert Kpis(processed=0, auto_approved_count=0).touchless_rate_pct is None


def test_route_outcome_defaults_auto_approved_false():
    route = RouteOutcome.model_validate(
        {"status": "pending_approval", "role": "approver", "assigned_to": None}
    )
    assert route.auto_approved is False
