import hashlib

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status

from ledgerlens.models import Role
from ledgerlens.repo import RepoError

from ..deps import Principal, get_principal
from ..schemas import UploadResponse
from ..services.extraction import extract_invoice
from ..services.ocr import OcrError, run_ocr

router = APIRouter(prefix="/invoices", tags=["invoices"])

MAX_BYTES = 10 * 1024 * 1024
UPLOAD_ROLES = {Role.ap_clerk, Role.admin}

_SIGNATURES = (
    (b"%PDF-", "pdf", "application/pdf"),
    (b"\x89PNG\r\n\x1a\n", "png", "image/png"),
    (b"\xff\xd8\xff", "jpg", "image/jpeg"),
)
_OCR_STATUS = {
    "tesseract_missing": status.HTTP_503_SERVICE_UNAVAILABLE,
    "poppler_missing": status.HTTP_503_SERVICE_UNAVAILABLE,
}


def sniff(data: bytes) -> tuple[str, str] | None:
    """(extension, content-type) from magic bytes; never trust the client's filename."""
    for magic, ext, ctype in _SIGNATURES:
        if data.startswith(magic):
            return ext, ctype
    return None


@router.post("/upload", response_model=UploadResponse, status_code=status.HTTP_201_CREATED)
def upload_invoice(
    file: UploadFile = File(...), principal: Principal = Depends(get_principal)
) -> UploadResponse:
    """Store file, hash it, OCR, extract, save the invoice, and audit it."""
    repo, cfg, user_id = principal.repo, principal.cfg, principal.user_id

    if principal.profile.role not in UPLOAD_ROLES:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Role cannot upload invoices")

    data = file.file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "File exceeds 10 MB")
    kind = sniff(data)
    if kind is None:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Upload a PDF, PNG or JPEG")
    ext, content_type = kind

    try:
        if not repo.has_consent("processing_invoices"):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Consent 'processing_invoices' required")

        content_hash = hashlib.sha256(data).hexdigest()
        path = f"{user_id}/{content_hash}.{ext}"  # content-addressed: same file, same path
        repo.upload_file(cfg.storage_bucket, path, data, content_type, exist_ok=True)

        try:
            ocr = run_ocr(
                data,
                langs=cfg.ocr_langs,
                tesseract_cmd=cfg.tesseract_cmd,
                poppler_path=cfg.poppler_path,
            )
        except OcrError as exc:
            raise HTTPException(
                _OCR_STATUS.get(exc.code.split(":")[0], status.HTTP_422_UNPROCESSABLE_CONTENT),
                exc.code,
            ) from exc

        allow_llm = (
            cfg.extraction_mode == "llm"
            and repo.setting("llm_enabled") == "true"
            and repo.has_consent("llm_processing")
        )
        extraction = extract_invoice(ocr, mode=cfg.extraction_mode, cfg=cfg, allow_llm=allow_llm)

        invoice = repo.create_invoice(
            extraction,
            user_id=user_id,
            file_path=path,
            content_hash=content_hash,
            raw_text=ocr.text,
        )
        audit_event = repo.log_event(
            "UPLOAD",
            "invoices",
            invoice.id,
            {
                "content_hash": content_hash,
                "file_path": path,
                "extraction_mode": extraction.mode,
                "fell_back": extraction.fell_back,
                "ocr_pages": ocr.pages,
                "ocr_mean_confidence": ocr.mean_confidence,
                "flags": [f.code for f in extraction.flags],
            },
        )
    except RepoError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, exc.message) from exc

    return UploadResponse(
        invoice_id=invoice.id,
        status=invoice.status,
        content_hash=content_hash,
        file_path=path,
        ocr_pages=ocr.pages,
        ocr_mean_confidence=ocr.mean_confidence,
        extraction=extraction,
        audit_event=audit_event,
    )
