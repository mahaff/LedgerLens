from uuid import UUID

import pandas as pd
import streamlit as st

from ..models import InvoiceStatus
from ..money import fmt_money_locale
from . import detail, onboarding
from .context import Ctx, tr
from .labels import auto_approved_badge


def _sar_display(inv, lang: str) -> str:
    """Queue always shows SAR figures (total_sar when present)."""
    amount = inv.total_sar if inv.total_sar is not None else inv.total
    return fmt_money_locale(amount, lang)


def render(ctx: Ctx) -> None:
    onboarding.heading_with_tip(tr("queue.title"), tr("queue.subtitle"), "queue")
    with st.container(border=True):
        h, tip = st.columns([10, 1], vertical_alignment="center")
        h.markdown(f"**{tr('onboard.box.queue_filters')}**")
        with tip:
            onboarding.section_tip("queue_filters")
        c1, c2 = st.columns(2, vertical_alignment="bottom")
        mine = c1.toggle(tr("queue.mine"), value=True, help=tr("help.queue.mine"))
        status = c2.selectbox(
            tr("queue.filter_status"),
            [""] + [s.value for s in InvoiceStatus],
            format_func=lambda s: tr("queue.all_statuses") if not s else tr(f"status.{s}"),
            help=tr("help.queue.status"),
        )
    invoices = ctx.repo.list_invoices(
        status=status or None, assigned_to=ctx.profile.id if mine else None
    )
    if not invoices:
        st.info(tr("queue.empty"), icon=":material/inbox:")
        return

    st.dataframe(
        pd.DataFrame(
            {
                tr("col.invoice_number"): [i.invoice_number or "-" for i in invoices],
                tr("col.doc_type"): [tr(f"doctype.{i.doc_type.value}") for i in invoices],
                tr("col.vendor"): [i.vendor_label(ctx.lang) for i in invoices],
                tr("col.currency"): [i.currency or "SAR" for i in invoices],
                tr("col.total_sar"): [_sar_display(i, ctx.lang) for i in invoices],
                tr("col.status"): [
                    (
                        f"{auto_approved_badge(ctx.lang)} · {tr(f'status.{i.status.value}')}"
                        if i.auto_approved
                        else tr(f"status.{i.status.value}")
                    )
                    for i in invoices
                ],
                tr("col.created"): [i.created_at.date().isoformat() if i.created_at else "-" for i in invoices],
            }
        ),
        width="stretch",
        hide_index=True,
    )

    open_id = st.session_state.pop("open_invoice_id", None)
    if open_id:
        st.divider()
        detail.render(ctx, UUID(str(open_id)))
        return

    chosen = st.selectbox(
        tr("queue.select"),
        invoices,
        format_func=lambda i: (
            f"{i.invoice_number or str(i.id)[:8]} - {_sar_display(i, ctx.lang)} SAR - "
            f"{auto_approved_badge(ctx.lang) + ' · ' if i.auto_approved else ''}"
            f"{tr(f'status.{i.status.value}')}"
        ),
        help=tr("help.queue.select"),
    )
    if chosen:
        st.divider()
        detail.render(ctx, chosen.id)
