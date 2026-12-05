"""Contract tests: the app calls the existing SQL functions in order and parses their output.

Matching / duplicate / anomaly / ZATCA / currency / credit-note *rules* live in Postgres
and are verified there; here we check the Python wiring never re-implements them.
"""

from uuid import UUID

import pytest
from postgrest.exceptions import APIError

from ledgerlens.models import DocType, InvoiceStatus, Role
from ledgerlens.pipeline import CREDIT_NOTE_STEPS, INVOICE_STEPS, run_pipeline
from ledgerlens.repo import Repo, RepoError
from tests.conftest import FakeClient

INV = UUID("55555555-5555-5555-5555-555555555555")
BUYER = "66666666-6666-6666-6666-666666666666"


def test_invoice_runs_sql_steps_in_order_with_string_uuid():
    client = FakeClient(
        {
            "match_invoice": {"status": "matched", "issues": 0},
            "check_duplicates": 0,
            "check_anomalies": 0,
            "zatca_check": 0,
            "check_currency": 0,
            "route_invoice": {"status": "pending_approval", "role": "approver", "assigned_to": None},
        }
    )
    run_pipeline(Repo(client), INV, doc_type=DocType.invoice)
    assert [c[0] for c in client.calls] == list(INVOICE_STEPS)
    assert all(c[1] == {"p_invoice_id": str(INV)} for c in client.calls)


def test_credit_note_skips_match_and_anomalies():
    client = FakeClient(
        {
            "check_credit_note": 0,
            "check_duplicates": 0,
            "zatca_check": 0,
            "check_currency": 0,
            "route_invoice": {"status": "pending_approval", "role": "approver", "assigned_to": None},
        }
    )
    res = run_pipeline(Repo(client), INV, doc_type=DocType.credit_note)
    assert [c[0] for c in client.calls] == list(CREDIT_NOTE_STEPS)
    assert "match_invoice" not in [c[0] for c in client.calls]
    assert "check_anomalies" not in [c[0] for c in client.calls]
    assert res.match_status == "skipped" and res.doc_type is DocType.credit_note


def test_unknown_currency_surfaces_exception_count():
    client = FakeClient(
        {
            "match_invoice": {"status": "matched", "issues": 0},
            "check_duplicates": 0,
            "check_anomalies": 0,
            "zatca_check": 0,
            "check_currency": 1,
            "route_invoice": {
                "status": "exception",
                "role": "finance_manager",
                "assigned_to": None,
            },
        }
    )
    res = run_pipeline(Repo(client), INV, doc_type="invoice")
    assert res.currency_issues == 1
    assert res.route.status is InvoiceStatus.exception
    assert res.needs_attention


def test_price_mismatch_routes_to_buyer_exception():
    client = FakeClient(
        {
            "match_invoice": {"status": "mismatch", "issues": 1},
            "check_duplicates": 0,
            "check_anomalies": 0,
            "zatca_check": 0,
            "check_currency": 0,
            "route_invoice": {"status": "exception", "role": "buyer", "assigned_to": BUYER},
        }
    )
    res = run_pipeline(Repo(client), INV, doc_type=DocType.invoice)
    assert res.match_status == "mismatch" and res.match_issues == 1
    assert res.route.status is InvoiceStatus.exception
    assert res.route.role is Role.buyer and str(res.route.assigned_to) == BUYER
    assert res.needs_attention and res.total_flags == 1


def test_no_po_result_without_issue_count_is_handled():
    client = FakeClient(
        {
            "match_invoice": {"status": "no_po"},
            "check_duplicates": 1,
            "check_anomalies": 2,
            "zatca_check": 3,
            "check_currency": 0,
            "route_invoice": {"status": "exception", "role": "buyer", "assigned_to": None},
        }
    )
    res = run_pipeline(Repo(client), INV, doc_type=DocType.invoice)
    assert res.match_status == "no_po" and res.match_issues == 0
    assert (res.duplicates, res.anomalies, res.zatca_issues) == (1, 2, 3)
    assert res.total_flags == 6


def test_database_error_surfaces_as_repo_error_and_stops():
    err = APIError({"message": "Illegal status change: paid -> matched", "code": "P0001"})
    client = FakeClient({"match_invoice": err})
    with pytest.raises(RepoError) as info:
        run_pipeline(Repo(client), INV, doc_type=DocType.invoice)
    assert "Illegal status change" in info.value.message
    assert [c[0] for c in client.calls] == ["match_invoice"]


def test_approval_and_rejection_pass_notes_through():
    client = FakeClient({})
    repo = Repo(client)
    repo.approve_invoice(INV, "ok")
    repo.reject_invoice(INV, "wrong price")
    assert client.calls == [
        ("approve_invoice", {"p_invoice_id": str(INV), "p_note": "ok"}),
        ("reject_invoice", {"p_invoice_id": str(INV), "p_note": "wrong price"}),
    ]


def test_separation_of_duties_error_is_propagated():
    err = APIError({"message": "Separation of duties: you cannot approve an invoice you uploaded"})
    with pytest.raises(RepoError) as info:
        Repo(FakeClient({"approve_invoice": err})).approve_invoice(INV, None)
    assert "Separation of duties" in info.value.message


def test_pipeline_rerun_is_idempotent_for_credit_notes():
    client = FakeClient(
        {
            "check_credit_note": 0,
            "check_duplicates": 0,
            "zatca_check": 0,
            "check_currency": 0,
            "route_invoice": {"status": "pending_approval", "role": "approver", "assigned_to": None},
        }
    )
    repo = Repo(client)
    run_pipeline(repo, INV, doc_type=DocType.credit_note)
    run_pipeline(repo, INV, doc_type=DocType.credit_note)
    assert [c[0] for c in client.calls] == list(CREDIT_NOTE_STEPS) * 2
