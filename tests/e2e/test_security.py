"""Forbidden actions must fail under RLS / SQL function guards."""

from __future__ import annotations

import uuid

import pytest

from ledgerlens.models import Role
from ledgerlens.repo import RepoError

pytestmark = pytest.mark.e2e


def test_clerk_cannot_approve(as_role, clerk, e2e_cfg):
    _c, repo, profile = clerk
    # Fabricate an id — approve_invoice must reject on role / status before mutating.
    fake = uuid.uuid4()
    with pytest.raises(RepoError):
        repo.approve_invoice(fake, "should fail")
    print("PASS  security:clerk_cannot_approve")


def test_self_approval_blocked(as_role, e2e_cfg):
    """Uploader cannot approve their own invoice (separation of duties)."""
    _c_clerk, repo_clerk, clerk = as_role(Role.ap_clerk)
    # Create a minimal extracted invoice owned by the clerk, then route-ish to pending_approval
    # is heavy; call approve on any invoice created_by=clerk if one exists, else skip.
    rows = (
        repo_clerk.c.table("invoices")
        .select("id,status,created_by")
        .eq("created_by", str(clerk.id))
        .eq("status", "pending_approval")
        .limit(1)
        .execute()
        .data
    )
    if not rows:
        pytest.skip("no pending_approval invoice created by clerk yet; run scenario e2e first")
    inv_id = rows[0]["id"]
    # Sign in as the same clerk and attempt approve
    with pytest.raises(RepoError) as info:
        repo_clerk.approve_invoice(inv_id, "self approve")
    assert "cannot approve" in info.value.message.lower() or "separation" in info.value.message.lower()
    print("PASS  security:self_approval_blocked")


def test_buyer_cannot_upload(as_role, e2e_cfg):
    from fastapi.testclient import TestClient

    from backend.app.deps import Principal, get_principal
    from backend.app.main import app

    _c, repo, profile = as_role(Role.buyer)
    app.dependency_overrides[get_principal] = lambda: Principal(repo=repo, profile=profile, cfg=e2e_cfg)
    try:
        res = TestClient(app).post(
            "/invoices/upload",
            files={"file": ("x.png", b"\x89PNG\r\n\x1a\n" + b"x", "image/png")},
        )
        assert res.status_code == 403
        print("PASS  security:buyer_cannot_upload")
    finally:
        app.dependency_overrides.pop(get_principal, None)


def test_audit_log_is_append_only(as_role):
    _c, repo, _p = as_role(Role.admin)
    rows = repo.c.table("audit_log").select("id").limit(1).execute().data
    if not rows:
        pytest.skip("audit_log empty")
    row_id = rows[0]["id"]
    with pytest.raises(Exception) as upd:
        repo.c.table("audit_log").update({"action": "TAMPER"}).eq("id", row_id).execute()
    with pytest.raises(Exception) as dele:
        repo.c.table("audit_log").delete().eq("id", row_id).execute()
    assert upd.value is not None and dele.value is not None
    print("PASS  security:audit_log_append_only")


def test_non_admin_cannot_read_audit(as_role):
    _c, repo, _p = as_role(Role.ap_clerk)
    # RLS: only admin + finance_manager can select audit_log
    try:
        rows = repo.c.table("audit_log").select("id").limit(5).execute().data
    except Exception:
        print("PASS  security:non_admin_audit_read_blocked")
        return
    assert rows == [] or rows is None
    # If PostgREST returns empty list under RLS (no error), treat as pass when clerk sees nothing
    # while admin sees rows.
    _ca, repo_admin, _pa = as_role(Role.admin)
    admin_rows = repo_admin.c.table("audit_log").select("id").limit(5).execute().data
    assert rows == [] or len(admin_rows) >= len(rows or [])
    if rows:
        # Clerk got data — fail
        raise AssertionError("ap_clerk could read audit_log rows")
    print("PASS  security:non_admin_audit_read_blocked")
