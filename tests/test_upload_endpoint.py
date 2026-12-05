import hashlib
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from backend.app.deps import Principal, get_config, get_principal
from backend.app.main import app
from backend.app.routers import invoices as router
from backend.app.schemas import OcrResult
from backend.app.services.ocr import OcrError
from ledgerlens.config import AppConfig
from ledgerlens.models import Invoice, Profile, Role
from ledgerlens.repo import RepoError
from tests.samples import SAMPLE_EN

PNG = b"\x89PNG\r\n\x1a\n" + b"synthetic-image-bytes"
PDF = b"%PDF-1.7\n" + b"synthetic-pdf-bytes"
CFG = AppConfig(supabase_url="http://localhost", supabase_anon_key="synthetic")
USER = uuid4()


class FakeRepo:
    def __init__(self, consent=True, upload_error=None, create_error=None, audit_ok=True):
        self.consent, self.upload_error, self.create_error, self.audit_ok = consent, upload_error, create_error, audit_ok
        self.uploads, self.created, self.events = [], [], []

    def has_consent(self, purpose):
        return self.consent if purpose == "processing_invoices" else False

    def setting(self, key):
        return "false"

    def upload_file(self, bucket, path, data, content_type, *, exist_ok=False):
        if self.upload_error:
            raise self.upload_error
        self.uploads.append((bucket, path, data, content_type))
        return path

    def create_invoice(self, ex, *, user_id, file_path, content_hash, raw_text):
        if self.create_error:
            raise self.create_error
        self.created.append({"ex": ex, "user_id": user_id, "file_path": file_path, "hash": content_hash, "text": raw_text})
        return Invoice(id=UUID("55555555-5555-5555-5555-555555555555"), status="extracted")

    def log_event(self, action, entity, entity_id, data):
        self.events.append((action, entity, entity_id, data))
        return self.audit_ok


@pytest.fixture
def make_client(monkeypatch):
    def build(role=Role.ap_clerk, ocr_result=None, ocr_error=None, **repo_kw):
        repo = FakeRepo(**repo_kw)
        profile = Profile(id=USER, role=role)
        app.dependency_overrides[get_principal] = lambda: Principal(repo=repo, profile=profile, cfg=CFG)

        def fake_ocr(data, **kw):
            if ocr_error:
                raise OcrError(ocr_error)
            return ocr_result or OcrResult.from_text(SAMPLE_EN)

        monkeypatch.setattr(router, "run_ocr", fake_ocr)
        return TestClient(app), repo

    yield build
    app.dependency_overrides.clear()


def post(client, data=PNG, name="invoice.png"):
    return client.post("/invoices/upload", files={"file": (name, data, "application/octet-stream")})


def test_happy_path_stores_hashes_extracts_saves_and_audits(make_client):
    client, repo = make_client()
    res = post(client)
    assert res.status_code == 201, res.text
    body = res.json()

    digest = hashlib.sha256(PNG).hexdigest()
    assert body["content_hash"] == digest
    assert body["file_path"] == f"{USER}/{digest}.png"
    assert body["status"] == "extracted" and body["audit_event"] is True
    assert body["extraction"]["invoice_number"] == "INV-77"
    assert body["extraction"]["total"] == "38640.00"  # money serialized as strings, never floats
    assert body["extraction"]["lines"][0]["unit_price"] == "3360.00"
    assert body["extraction"]["confidence"]["total"] > 0
    assert body["extraction"]["needs_review"] is False

    (bucket, path, data, ctype), = repo.uploads
    assert (bucket, data, ctype) == ("invoices", PNG, "image/png") and path == body["file_path"]
    created = repo.created[0]
    assert created["hash"] == digest and created["user_id"] == USER and "Invoice No" in created["text"]
    action, entity, entity_id, payload = repo.events[0]
    assert (action, entity) == ("UPLOAD", "invoices") and payload["content_hash"] == digest
    assert payload["extraction_mode"] == "rules" and payload["flags"] == []


def test_pdf_is_accepted_and_typed_by_magic_bytes_not_filename(make_client):
    client, repo = make_client()
    assert post(client, PDF, name="whatever.exe").status_code == 201
    assert repo.uploads[0][3] == "application/pdf" and repo.uploads[0][1].endswith(".pdf")


def test_arithmetic_flags_are_returned_for_review(make_client):
    bad = SAMPLE_EN.replace("Total 38,640.00", "Total 40,000.00")
    client, _ = make_client(ocr_result=OcrResult.from_text(bad))
    body = post(client).json()
    assert [f["code"] for f in body["extraction"]["flags"]] == ["total_mismatch"]
    assert body["extraction"]["needs_review"] is True


def test_missing_audit_function_does_not_fail_the_upload(make_client):
    client, _ = make_client(audit_ok=False)
    res = post(client)
    assert res.status_code == 201 and res.json()["audit_event"] is False


def test_existing_identical_file_in_storage_is_not_an_error(make_client):
    client, repo = make_client(upload_error=RepoError("storage_upload", "The resource already exists"))
    assert post(client).status_code == 201 and len(repo.created) == 1


def test_other_storage_errors_surface_as_502(make_client):
    client, repo = make_client(upload_error=RepoError("storage_upload", "bucket not found"))
    res = post(client)
    assert res.status_code == 502 and repo.created == []


@pytest.mark.parametrize("role", [Role.buyer, Role.warehouse, Role.approver, Role.finance_manager])
def test_only_clerks_and_admins_may_upload(make_client, role):
    client, repo = make_client(role=role)
    assert post(client).status_code == 403 and repo.uploads == []


def test_admin_may_upload(make_client):
    client, _ = make_client(role=Role.admin)
    assert post(client).status_code == 201


def test_consent_is_required_before_anything_is_stored(make_client):
    client, repo = make_client(consent=False)
    res = post(client)
    assert res.status_code == 403 and repo.uploads == [] and repo.created == []


def test_rejects_non_documents_and_oversized_files(make_client, monkeypatch):
    client, repo = make_client()
    assert post(client, b"MZ\x90\x00 not a document", name="a.pdf").status_code == 415
    monkeypatch.setattr(router, "MAX_BYTES", 10)
    assert post(client, PNG).status_code == 413
    assert repo.uploads == []


@pytest.mark.parametrize(
    "code,status",
    [("tesseract_missing", 503), ("poppler_missing", 503), ("language_missing:ara", 422), ("unreadable_file", 422), ("unsupported_file", 422)],
)
def test_ocr_errors_map_to_http_statuses(make_client, code, status):
    client, repo = make_client(ocr_error=code)
    res = post(client)
    assert res.status_code == status and res.json()["detail"] == code and repo.created == []


def test_database_failure_when_saving_is_a_502(make_client):
    client, _ = make_client(create_error=RepoError("insert_invoice", "new row violates row-level security policy"))
    res = post(client)
    assert res.status_code == 502 and "row-level security" in res.json()["detail"]


def test_missing_bearer_token_is_401():
    app.dependency_overrides[get_config] = lambda: CFG
    try:
        res = TestClient(app).post("/invoices/upload", files={"file": ("a.png", PNG)})
        assert res.status_code == 401
    finally:
        app.dependency_overrides.clear()


def test_health():
    assert TestClient(app).get("/health").json() == {"status": "ok"}
