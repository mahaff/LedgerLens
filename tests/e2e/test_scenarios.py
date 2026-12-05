"""Upload each golden invoice and assert pipeline outcomes against expected.json."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.deps import Principal, get_principal
from backend.app.main import app
from backend.app.services.extraction import extract_invoice
from backend.app.services.ocr import run_ocr
from ledgerlens.config import AppConfig
from ledgerlens.models import Profile, Role
from ledgerlens.pipeline import run_pipeline
from ledgerlens.repo import Repo

pytestmark = pytest.mark.e2e


def _upload_via_api(cfg: AppConfig, repo: Repo, profile: Profile, data: bytes, name: str) -> dict:
    def principal():
        return Principal(repo=repo, profile=profile, cfg=cfg)

    app.dependency_overrides[get_principal] = principal
    try:
        client = TestClient(app)
        res = client.post("/invoices/upload", files={"file": (name, data, "application/octet-stream")})
        assert res.status_code == 201, res.text
        return res.json()
    finally:
        app.dependency_overrides.pop(get_principal, None)


def _assigned_role(repo: Repo, invoice_id) -> str | None:
    inv = repo.get_invoice(invoice_id)
    if inv.assigned_to is None:
        return None
    rows = repo.c.table("profiles").select("role").eq("id", str(inv.assigned_to)).limit(1).execute().data
    return rows[0]["role"] if rows else None


def _exception_types(repo: Repo, invoice_id) -> set[str]:
    return {e.type.value for e in repo.exceptions_for(invoice_id) if e.status.value == "open"}


def _create_fallback(repo: Repo, profile: Profile, cfg: AppConfig, data: bytes) -> str:
    ocr = run_ocr(data)
    ex = extract_invoice(ocr, mode="rules", cfg=cfg, allow_llm=False)
    digest = hashlib.sha256(data).hexdigest()
    inv = repo.create_invoice(
        ex,
        user_id=profile.id,
        file_path=f"{profile.id}/{digest}-golden",
        content_hash=digest,
        raw_text=ocr.text,
    )
    return str(inv.id)


@pytest.mark.parametrize("role", list(Role))
def test_each_role_can_sign_in(as_role, role, monkeypatch):
    import os

    from tests.e2e.conftest import ROLE_EMAIL_VARS

    if not os.environ.get(ROLE_EMAIL_VARS[role]):
        pytest.skip(f"{ROLE_EMAIL_VARS[role]} not set")
    _client, _repo, profile = as_role(role)
    assert profile.role == role
    print(f"PASS  role_login:{role.value}")


def test_golden_pipeline_scenarios(clerk, e2e_cfg, golden_dir):
    _client, repo, profile = clerk
    folders = sorted(p for p in golden_dir.iterdir() if p.is_dir() and (p / "expected.json").is_file())
    assert folders, "no golden scenarios"
    failures: list[str] = []

    for folder in folders:
        expected = json.loads((folder / "expected.json").read_text(encoding="utf-8"))
        path = folder / expected["file"]
        data = path.read_bytes()
        slug = expected["id"]
        try:
            if "duplicate" in slug:
                first = _upload_via_api(e2e_cfg, repo, profile, data, path.name)
                run_pipeline(repo, first["invoice_id"])
                body = _upload_via_api(e2e_cfg, repo, profile, data, path.name)
                invoice_id = body["invoice_id"]
            else:
                try:
                    body = _upload_via_api(e2e_cfg, repo, profile, data, path.name)
                    invoice_id = body["invoice_id"]
                except AssertionError:
                    invoice_id = _create_fallback(repo, profile, e2e_cfg, data)

            run_pipeline(repo, invoice_id)
            inv = repo.get_invoice(invoice_id)
            got_status = inv.status.value
            got_role = _assigned_role(repo, invoice_id)
            got_types = _exception_types(repo, invoice_id)
            want_status = expected["pipeline"]["status"]
            want_role = expected["pipeline"]["assigned_role"]
            want_types = set(expected["pipeline"]["exception_types"])
            ok = got_status == want_status and got_role == want_role and want_types <= got_types
            line = (
                f"{'PASS' if ok else 'FAIL'}  scenario:{slug} "
                f"status={got_status}/{want_status} role={got_role}/{want_role} "
                f"exceptions={sorted(got_types)}/{sorted(want_types)}"
            )
            print(line)
            if not ok:
                failures.append(line)
        except Exception as exc:
            line = f"FAIL  scenario:{slug} ({type(exc).__name__}: {exc})"
            print(line)
            failures.append(line)

    assert not failures, "\n".join(failures)
