import hashlib
from datetime import date

import pandas as pd
import streamlit as st
from pydantic import ValidationError

from backend.app.schemas import LOW_CONFIDENCE, REQUIRED_FIELDS, InvoiceExtraction
from backend.app.services.extraction import apply_doc_type_override, extract_invoice
from backend.app.services.ocr import OcrError, run_ocr

from ..models import DocType, ExtractedInvoice, ExtractedLine
from ..pipeline import run_pipeline
from ..repo import RepoError, safe_filename
from . import onboarding
from .context import Ctx, tr
from .labels import auto_approved_badge, route_outcome_label

DRAFT = "draft"
LINE_COLS = ("sku", "description", "qty", "unit_price", "line_total")
DOC_OVERRIDE = "upload_doc_type"


def _llm_allowed(ctx: Ctx) -> bool:
    return (
        ctx.cfg.extraction_mode == "llm"
        and ctx.cfg.llm_configured
        and ctx.repo.setting("llm_enabled") == "true"
        and ctx.repo.has_consent("llm_processing")
    )


def _ocr_error(code: str) -> str:
    if code.startswith("language_missing"):
        return tr("upload.err_language", langs=code.split(":", 1)[1])
    return {
        "poppler_missing": tr("upload.err_poppler"),
        "unsupported_file": tr("upload.err_file"),
        "unreadable_file": tr("upload.err_file"),
    }.get(code, tr("upload.err_tesseract"))


def _process(ctx: Ctx, name: str, data: bytes) -> None:
    try:
        ocr = run_ocr(
            data,
            langs=ctx.cfg.ocr_langs,
            tesseract_cmd=ctx.cfg.tesseract_cmd,
            poppler_path=ctx.cfg.poppler_path,
        )
    except OcrError as exc:
        st.error(_ocr_error(exc.code))
        return
    ex = extract_invoice(
        ocr, mode=ctx.cfg.extraction_mode, cfg=ctx.cfg, allow_llm=_llm_allowed(ctx)
    )
    ex = apply_doc_type_override(ex, st.session_state.get(DOC_OVERRIDE, "auto"))
    st.session_state[DRAFT] = {
        "name": name,
        "hash": hashlib.sha256(data).hexdigest(),
        "data": data,
        "text": ocr.text,
        "ex": ex,
    }


def _review(ctx: Ctx, draft: dict) -> None:
    ex: InvoiceExtraction = draft["ex"]
    h = draft["hash"][:12]
    st.subheader(tr("upload.review"))
    if not draft["text"].strip():
        st.warning(tr("upload.ocr_empty"))
    if ex.mode == "llm":
        st.caption(tr("upload.llm_used"))
    elif ex.fell_back:
        st.caption(tr("upload.llm_fallback"))
    for flag in ex.flags:
        st.warning(
            tr(
                f"flag.{flag.code}",
                expected=flag.expected if flag.expected is not None else "-",
                actual=flag.actual if flag.actual is not None else "-",
                detail=flag.detail or "-",
            )
        )
    low = [f for f in REQUIRED_FIELDS if ex.confidence.get(f, 0.0) < LOW_CONFIDENCE]
    if low:
        st.info(tr("upload.low_confidence", fields=", ".join(tr(f"field.{f}") for f in low)))

    with st.form(f"review-{h}"):
        c1, c2 = st.columns(2)
        vat = c1.text_input(tr("field.vendor_vat"), ex.vendor_vat or "", key=f"{h}-vat")
        inv_no = c2.text_input(tr("field.invoice_number"), ex.invoice_number or "", key=f"{h}-no")
        issue = c1.date_input(tr("field.issue_date"), ex.issue_date or date.today(), key=f"{h}-date")
        po = c2.text_input(tr("field.po_number"), ex.po_number or "", key=f"{h}-po")
        subtotal = c1.text_input(tr("field.subtotal"), str(ex.subtotal or ""), key=f"{h}-sub")
        vat_amt = c2.text_input(tr("field.vat_amount"), str(ex.vat_amount or ""), key=f"{h}-vatamt")
        total = c1.text_input(tr("field.total"), str(ex.total or ""), key=f"{h}-tot")
        iban = c2.text_input(tr("field.iban"), ex.iban or "", key=f"{h}-iban")
        currency = c1.text_input(tr("field.currency"), ex.currency or "SAR", key=f"{h}-cur")
        related = c2.text_input(
            tr("field.related_invoice_number"),
            ex.related_invoice_number or "",
            key=f"{h}-rel",
        )
        doc_type = st.selectbox(
            tr("field.doc_type"),
            [DocType.invoice.value, DocType.credit_note.value],
            index=0 if ex.doc_type == DocType.invoice else 1,
            format_func=lambda v: tr(f"doctype.{v}"),
            key=f"{h}-doc",
        )

        st.markdown(f"**{tr('upload.lines')}**")
        frame = pd.DataFrame(
            [
                {
                    "sku": ln.sku or "",
                    "description": ln.description or "",
                    "qty": str(ln.qty or ""),
                    "unit_price": str(ln.unit_price or ""),
                    "line_total": str(ln.line_total or ""),
                }
                for ln in ex.lines
            ],
            columns=list(LINE_COLS),
        )
        edited = st.data_editor(
            frame,
            num_rows="dynamic",
            key=f"{h}-lines",
            column_config={c: st.column_config.TextColumn(tr(f"col.{c}")) for c in LINE_COLS},
        )
        submitted = st.form_submit_button(
            tr("upload.save"), type="primary", help=tr("help.upload.save")
        )

    if not submitted:
        return

    try:
        lines = [
            ExtractedLine(**{c: (row[c] or None) for c in LINE_COLS})
            for row in edited.to_dict("records")
            if any(row[c] for c in LINE_COLS)
        ]
        final = ExtractedInvoice(
            vendor_vat=vat.strip() or None,
            invoice_number=inv_no.strip() or None,
            issue_date=issue,
            po_number=po.strip().upper() or None,
            currency=(currency or "SAR").strip().upper(),
            doc_type=DocType(doc_type),
            related_invoice_number=related.strip().upper() or None,
            subtotal=subtotal,
            vat_amount=vat_amt,
            total=total,
            iban=iban.replace(" ", "").upper() or None,
            lines=lines,
            confidence=ex.confidence,
        )
        if final.doc_type is DocType.credit_note:
            from ledgerlens.money import money as _money

            def _pos(v):
                return None if v is None else _money(abs(v))

            final.subtotal, final.vat_amount, final.total = _pos(final.subtotal), _pos(final.vat_amount), _pos(final.total)
            final.lines = [
                ExtractedLine(
                    sku=ln.sku,
                    description=ln.description,
                    qty=ln.qty,
                    unit_price=_pos(ln.unit_price),
                    line_total=_pos(ln.line_total),
                )
                for ln in final.lines
            ]
    except (ValidationError, ValueError):
        st.error(tr("upload.invalid"))
        return

    # NULL amounts would make the SQL ZATCA comparisons evaluate to NULL (silent pass).
    if None in (final.subtotal, final.vat_amount, final.total) or not (
        final.invoice_number and final.vendor_vat
    ):
        st.error(tr("upload.required"))
        return

    try:
        # Content-addressed path (matches API): re-uploading the same bytes reuses storage.
        ext = "pdf" if draft["name"].lower().endswith(".pdf") else "png"
        path = f"{ctx.profile.id}/{h}.{ext}"
        ctype = "application/pdf" if ext == "pdf" else "image/png"
        ctx.repo.upload_file(
            ctx.cfg.storage_bucket, path, draft["data"], ctype, exist_ok=True
        )
        invoice = ctx.repo.create_invoice(
            final,
            user_id=ctx.profile.id,
            file_path=path,
            content_hash=draft["hash"],
            raw_text=draft["text"],
        )
        result = run_pipeline(ctx.repo, invoice.id, doc_type=final.doc_type)
    except RepoError as exc:
        st.error(tr("action.failed"))
        if "already exists" in exc.message or "Duplicate" in exc.message or "409" in exc.message:
            st.caption(tr("upload.duplicate_file"))
        else:
            st.caption(exc.message)
        return

    st.session_state.pop(DRAFT, None)
    route_label = route_outcome_label(result.route, ctx.lang)
    st.success(tr("upload.saved", status=route_label))
    if result.was_auto_approved:
        st.markdown(auto_approved_badge(ctx.lang))
        st.caption(tr("upload.auto_approved_hint"))
    elif result.route.role is not None:
        st.caption(tr("upload.routed_to", role=tr(f"role.{result.route.role.value}")))
    st.write(
        tr(
            "upload.result",
            match=result.match_issues,
            dup=result.duplicates,
            anomaly=result.anomalies,
            zatca=result.zatca_issues,
            currency=result.currency_issues,
            credit=result.credit_note_issues,
        )
    )


def render(ctx: Ctx) -> None:
    onboarding.heading_with_tip(tr("upload.title"), tr("upload.subtitle"), "upload")
    if not ctx.repo.has_consent("processing_invoices"):
        st.info(tr("upload.consent_needed"), icon=":material/privacy_tip:")
        if st.button(tr("privacy.grant")):
            try:
                ctx.repo.grant_consent(ctx.profile.id, "processing_invoices")
                st.rerun()
            except RepoError as exc:
                st.error(tr("action.failed"))
                st.caption(exc.message)
        return

    with st.container(border=True):
        h, tip = st.columns([10, 1], vertical_alignment="center")
        h.markdown(f"**{tr('onboard.box.upload_steps')}**")
        with tip:
            onboarding.section_tip("upload_steps")
        st.selectbox(
            tr("upload.doc_type"),
            ["auto", DocType.invoice.value, DocType.credit_note.value],
            format_func=lambda v: tr(f"doctype.{v}"),
            key=DOC_OVERRIDE,
            help=tr("upload.doc_type_help"),
        )
        file = st.file_uploader(
            tr("upload.file"), type=["pdf", "png", "jpg", "jpeg"], help=tr("help.upload.file")
        )
        if file and st.button(tr("upload.process"), help=tr("help.upload.process")):
            with st.spinner(tr("upload.ocr_running")):
                _process(ctx, file.name, file.getvalue())

    draft = st.session_state.get(DRAFT)
    if draft:
        _review(ctx, draft)
