from uuid import UUID

import pandas as pd
import streamlit as st

from .. import zatca
from ..models import DocType, ExceptionStatus, InvoiceStatus
from ..money import fmt_money, fmt_sar_equivalent, to_decimal
from ..pipeline import run_pipeline
from ..repo import RepoError
from .context import APPROVER_ROLES, UPLOAD_ROLES, Ctx, tr
from .labels import auto_approved_badge, format_auto_approve_audit

MATCH_COLS = (
    "sku",
    "po_price",
    "invoice_price",
    "price_variance_pct",
    "po_qty",
    "received_qty",
    "prior_invoiced_qty",
    "invoice_qty",
)


def _fail(exc: RepoError) -> None:
    st.error(tr("action.failed"))
    st.caption(exc.message)


def _dec(value: object) -> str:
    try:
        return str(to_decimal(value))
    except ValueError:
        return "-" if value is None else str(value)


def render(ctx: Ctx, invoice_id: UUID) -> None:
    repo = ctx.repo
    try:
        repo.log_invoice_view(invoice_id)  # PDPL access log
        inv = repo.get_invoice(invoice_id)
    except RepoError as exc:
        _fail(exc)
        return

    st.subheader(tr("detail.title", number=inv.invoice_number or str(inv.id)[:8]))
    if inv.doc_type == DocType.credit_note:
        st.markdown(f":material/undo: **{tr('detail.credit_badge')}**")
        if inv.related_invoice_number:
            st.caption(tr("field.related_invoice_number") + f": {inv.related_invoice_number}")
        if inv.related_invoice_id:
            if st.button(
                tr("detail.open_related", number=inv.related_invoice_number or str(inv.related_invoice_id)[:8]),
                key=f"rel-{inv.id}",
            ):
                st.session_state["open_invoice_id"] = str(inv.related_invoice_id)
                st.rerun()
    if inv.auto_approved:
        st.markdown(f"**{auto_approved_badge(ctx.lang)}**")
    c = st.columns(4)
    c[0].metric(tr("col.status"), tr(f"status.{inv.status.value}"))
    c[1].metric(tr("col.vendor"), inv.vendor_label(ctx.lang))
    c[2].metric(
        tr("field.total"),
        fmt_sar_equivalent(
            inv.total,
            inv.currency,
            total_sar=inv.total_sar,
            exchange_rate=inv.exchange_rate,
            lang=ctx.lang,
        ),
    )
    c[3].metric(tr("field.po_number"), inv.po_number or "-")
    st.caption(
        f"{tr('field.subtotal')}: {fmt_money(inv.subtotal)} | "
        f"{tr('field.vat_amount')}: {fmt_money(inv.vat_amount)} | "
        f"{tr('field.issue_date')}: {inv.issue_date or '-'} | "
        f"{tr('field.currency')}: {inv.currency or 'SAR'}"
    )
    if inv.currency and inv.currency.upper() != "SAR" and inv.total_sar is not None:
        st.info(
            f"{tr('detail.sar_equiv')}: {fmt_money(inv.total_sar)} "
            f"({tr('field.exchange_rate')}: {fmt_money(inv.exchange_rate)})",
            icon=":material/currency_exchange:",
        )
    if inv.file_path and (url := repo.signed_url(ctx.cfg.storage_bucket, inv.file_path)):
        st.link_button(tr("detail.open_file"), url)

    lines = repo.invoice_lines(invoice_id)
    if lines:
        st.markdown(f"**{tr('upload.lines')}**")
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        tr("col.sku"): ln.sku,
                        tr("col.description"): ln.description,
                        tr("col.qty"): _dec(ln.qty),
                        tr("col.unit_price"): _dec(ln.unit_price),
                        tr("col.line_total"): _dec(ln.line_total),
                    }
                    for ln in lines
                ]
            ),
            hide_index=True,
            width="stretch",
        )

    match = repo.latest_match(invoice_id)
    if match and match.details:
        st.markdown(f"**{tr('detail.match')}** ({match.status})")
        st.dataframe(
            pd.DataFrame(
                [{tr(f"match.{k}"): _dec(d.get(k)) if k != "sku" else d.get(k) for k in MATCH_COLS} for d in match.details if "po_price" in d]
            ),
            hide_index=True,
            width="stretch",
        )

    exceptions = repo.exceptions_for(invoice_id)
    st.markdown(f"**{tr('detail.exceptions')}**")
    if not exceptions:
        st.success(tr("detail.no_exceptions"))
    for ex in exceptions:
        label = f"[{tr(f'sev.{ex.severity.value}')}] {tr(f'etype.{ex.type.value}')} - {tr(f'exstatus.{ex.status.value}')}"
        with st.expander(label, expanded=ex.status == ExceptionStatus.open):
            st.write(ex.message(ctx.lang))
            if ex.resolution_note:
                st.caption(ex.resolution_note)
            if ex.status == ExceptionStatus.open:
                note = st.text_input(tr("detail.note"), key=f"res-{ex.id}", help=tr("help.detail.note"))
                if st.button(tr("detail.resolve"), key=f"resbtn-{ex.id}"):
                    try:
                        repo.resolve_exception(ex.id, note)
                        st.rerun()
                    except RepoError as exc:
                        _fail(exc)

    if ctx.profile.role in UPLOAD_ROLES and inv.status in {
        InvoiceStatus.extracted,
        InvoiceStatus.matched,
        InvoiceStatus.exception,
    }:
        if st.button(tr("detail.rerun"), help=tr("help.detail.rerun")):
            try:
                run_pipeline(repo, invoice_id)
                st.rerun()
            except RepoError as exc:
                _fail(exc)

    if inv.status == InvoiceStatus.pending_approval and ctx.profile.role in APPROVER_ROLES:
        st.markdown(f"**{tr('detail.decision')}**")
        if inv.created_by == ctx.profile.id:
            st.warning(tr("detail.sod"))
        note = st.text_input(tr("detail.note"), key=f"dec-{invoice_id}", help=tr("help.detail.note"))
        a, r = st.columns(2)
        if a.button(
            tr("detail.approve"),
            type="primary",
            disabled=inv.created_by == ctx.profile.id,
            help=tr("help.detail.approve"),
        ):
            try:
                repo.approve_invoice(invoice_id, note or None)
                st.rerun()
            except RepoError as exc:
                _fail(exc)
        if r.button(tr("detail.reject"), help=tr("help.detail.reject")):
            try:
                repo.reject_invoice(invoice_id, note)
                st.rerun()
            except RepoError as exc:
                _fail(exc)

    _audit_timeline(ctx, invoice_id)

    if inv.status in {InvoiceStatus.approved, InvoiceStatus.paid}:
        _zatca_section(ctx, inv)


def _audit_timeline(ctx: Ctx, invoice_id: UUID) -> None:
    try:
        rows = ctx.repo.audit_for_invoice(invoice_id)
    except RepoError as exc:
        _fail(exc)
        return
    auto_rows = [r for r in rows if r.action == "AUTO_APPROVE"]
    if not auto_rows:
        return
    st.markdown(f"**{tr('detail.audit_timeline')}**")
    for row in auto_rows:
        when = row.at.isoformat(timespec="seconds") if row.at else "-"
        st.info(
            f"{when} · {tr('detail.auto_approve_action')} — "
            f"{format_auto_approve_audit(row.after_data, ctx.lang)}",
            icon=":material/verified:",
        )


def _zatca_section(ctx: Ctx, inv) -> None:
    chain = ctx.repo.chain_for(inv.id)
    st.markdown(f"**{tr('detail.zatca_record')}**")
    if chain:
        st.caption(f"ICV {chain['icv']} | {chain['invoice_hash']}")
        return
    vendor = ctx.repo.get_vendor(inv.vendor_id) if inv.vendor_id else None
    ready = vendor and vendor.vat_number and inv.invoice_number and inv.issue_date and None not in (
        inv.subtotal,
        inv.vat_amount,
        inv.total,
    )
    if not ready:
        st.caption(tr("detail.zatca_incomplete"))
        return
    if st.button(tr("detail.zatca_generate")):
        rec = zatca.build_record(
            seller_name=vendor.name,
            seller_vat=vendor.vat_number,
            invoice_number=inv.invoice_number,
            issue_date=inv.issue_date,
            subtotal=inv.subtotal,
            vat_amount=inv.vat_amount,
            total=inv.total,
        )
        try:
            ctx.repo.add_to_chain(inv.id, rec.invoice_hash, rec.qr_base64)
            st.rerun()
        except RepoError as exc:
            _fail(exc)
