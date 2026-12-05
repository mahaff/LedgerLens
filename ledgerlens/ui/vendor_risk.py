"""Vendor risk overview and drill-down (read-only; scores come from SQL views)."""

from __future__ import annotations

from collections import Counter
from datetime import datetime
from decimal import Decimal
from uuid import UUID

import pandas as pd
import streamlit as st

from ..models import RiskLevel, VendorRiskRow
from ..money import fmt_money_locale
from ..repo import RepoError
from . import detail, onboarding
from .context import Ctx, tr
from .theme import kpi_cards

LEVEL_ICON = {
    RiskLevel.high: ":material/warning:",
    RiskLevel.medium: ":material/error:",
    RiskLevel.low: ":material/check_circle:",
}


def risk_level_label(level: RiskLevel | str, lang: str | None = None) -> str:
    """Text + icon (never colour alone)."""
    value = RiskLevel(level) if not isinstance(level, RiskLevel) else level
    icon = LEVEL_ICON.get(value, ":material/help:")
    return f"{icon} {tr(f'risk.level.{value.value}')}"


def filter_vendors(
    rows: list[VendorRiskRow],
    *,
    level: str | None = None,
    query: str = "",
) -> list[VendorRiskRow]:
    """Pure filter used by the page and unit tests."""
    q = (query or "").strip().casefold()
    out: list[VendorRiskRow] = []
    for row in rows:
        if level and level != "all" and row.risk_level.value != level:
            continue
        if q:
            hay = f"{row.name} {row.name_ar or ''}".casefold()
            if q not in hay:
                continue
        out.append(row)
    return out


def _month_key(value: object) -> str:
    if value is None:
        return "-"
    if hasattr(value, "strftime"):
        return value.strftime("%Y-%m")  # type: ignore[union-attr]
    text = str(value)
    return text[:7] if len(text) >= 7 else text


def _fail(exc: RepoError) -> None:
    st.error(tr("vr.error"))
    st.caption(exc.message)


def _overview_kpis(rows: list[VendorRiskRow], lang: str) -> None:
    counts = Counter(r.risk_level for r in rows)
    total_spend = sum((r.net_spend_sar for r in rows), Decimal("0.00"))
    kpi_cards(
        [
            (tr("vr.kpi.high"), str(counts.get(RiskLevel.high, 0))),
            (tr("vr.kpi.medium"), str(counts.get(RiskLevel.medium, 0))),
            (tr("vr.kpi.low"), str(counts.get(RiskLevel.low, 0))),
            (tr("vr.kpi.vendors"), str(len(rows))),
            (
                tr("vr.kpi.net_spend"),
                f"{fmt_money_locale(total_spend, lang)} {tr('common.sar')}",
            ),
        ],
        lang,
    )


def _score_help() -> None:
    with st.expander(tr("vr.score_help.title")):
        st.markdown(tr("vr.score_help.body"))


def _render_table(rows: list[VendorRiskRow], lang: str) -> None:
    frame = pd.DataFrame(
        {
            tr("vr.col.name"): [r.label(lang) for r in rows],
            tr("vr.col.invoice_count"): [r.invoice_count for r in rows],
            tr("vr.col.net_spend_sar"): [fmt_money_locale(r.net_spend_sar, lang) for r in rows],
            tr("vr.col.exception_rate_pct"): [
                "-" if r.exception_rate_pct is None else f"{r.exception_rate_pct}"
                for r in rows
            ],
            tr("vr.col.open_exceptions"): [r.open_exceptions for r in rows],
            tr("vr.col.duplicate_flags"): [r.duplicate_flags for r in rows],
            tr("vr.col.iban_changes"): [r.iban_changes for r in rows],
            tr("vr.col.risk_score"): [str(r.risk_score) for r in rows],
            tr("vr.col.risk_level"): [risk_level_label(r.risk_level) for r in rows],
        }
    )
    st.dataframe(frame, hide_index=True, width="stretch")


def _drill_down(ctx: Ctx, row: VendorRiskRow) -> None:
    repo = ctx.repo
    vendor_id = row.resolved_id()
    st.subheader(tr("vr.drill.title", name=row.label(ctx.lang)))
    kpi_cards(
        [
            (tr("vr.col.risk_score"), str(row.risk_score)),
            (tr("vr.col.risk_level"), risk_level_label(row.risk_level)),
            (tr("vr.col.invoice_count"), str(row.invoice_count)),
            (tr("vr.col.open_exceptions"), str(row.open_exceptions)),
            (
                tr("vr.col.net_spend_sar"),
                f"{fmt_money_locale(row.net_spend_sar, ctx.lang)} {tr('common.sar')}",
            ),
        ],
        ctx.lang,
    )

    try:
        monthly = repo.vendor_monthly_spend(vendor_id)
        ibans = repo.vendor_iban_history(vendor_id)
        exceptions = repo.exceptions_for_vendor(vendor_id)
        invoices = repo.invoices_for_vendor(vendor_id)
    except RepoError as exc:
        _fail(exc)
        return

    st.markdown(f"**{tr('vr.drill.monthly')}**")
    if not monthly:
        st.info(tr("vr.drill.monthly_empty"), icon=":material/info:")
    else:
        # Pass Decimal through pandas; money stays Decimal end-to-end.
        chart = pd.DataFrame(
            {
                tr("vr.col.month"): [_month_key(m.month) for m in monthly],
                tr("vr.col.net_spend_sar"): [m.net_spend_sar for m in monthly],
            }
        ).set_index(tr("vr.col.month"))
        st.bar_chart(chart)

    st.markdown(f"**{tr('vr.drill.iban')}**")
    if not ibans:
        st.info(tr("vr.drill.iban_empty"), icon=":material/info:")
    else:
        mismatched = [r for r in ibans if not r.matches_master]
        if mismatched:
            st.warning(tr("vr.drill.iban_mismatch_warn", n=len(mismatched)), icon=":material/warning:")
        st.dataframe(
            pd.DataFrame(
                {
                    tr("vr.col.iban"): [r.iban or "-" for r in ibans],
                    tr("vr.col.matches_master"): [
                        tr("vr.yes") if r.matches_master else tr("vr.no") for r in ibans
                    ],
                    tr("vr.col.first_seen"): [
                        (r.first_seen or r.seen_at or datetime.min).isoformat(timespec="seconds")
                        if (r.first_seen or r.seen_at)
                        else "-"
                        for r in ibans
                    ],
                    tr("vr.col.last_seen"): [
                        (r.last_seen or r.seen_at).isoformat(timespec="seconds")
                        if (r.last_seen or r.seen_at)
                        else "-"
                        for r in ibans
                    ],
                    tr("col.invoice_number"): [r.invoice_number or "-" for r in ibans],
                }
            ),
            hide_index=True,
            width="stretch",
        )

    st.markdown(f"**{tr('vr.drill.exceptions')}**")
    if not exceptions:
        st.success(tr("vr.drill.exceptions_empty"))
    else:
        by_type = Counter(e.type for e in exceptions)
        st.dataframe(
            pd.DataFrame(
                {
                    tr("vr.col.exception_type"): [tr(f"etype.{t.value}") for t in by_type],
                    tr("vr.col.count"): list(by_type.values()),
                }
            ),
            hide_index=True,
            width="stretch",
        )

    st.markdown(f"**{tr('vr.drill.invoices')}**")
    if not invoices:
        st.info(tr("vr.drill.invoices_empty"), icon=":material/inbox:")
        return
    labels = {
        str(i.id): (
            f"{i.invoice_number or str(i.id)[:8]} · "
            f"{fmt_money_locale(i.total_sar if i.total_sar is not None else i.total, ctx.lang)} SAR · "
            f"{tr(f'status.{i.status.value}')}"
        )
        for i in invoices
    }
    pick = st.selectbox(
        tr("vr.drill.open_invoice"),
        list(labels.keys()),
        format_func=lambda k: labels[k],
        key=f"vr-inv-{vendor_id}",
    )
    if pick and st.button(tr("vr.drill.view_invoice"), key=f"vr-open-{vendor_id}"):
        inv_id = UUID(pick)
        try:
            repo.log_invoice_view(inv_id, purpose="vendor_risk")
        except RepoError as exc:
            _fail(exc)
            return
        st.session_state["open_invoice_id"] = str(inv_id)
        st.divider()
        detail.render(ctx, inv_id)


def render(ctx: Ctx) -> None:
    onboarding.heading_with_tip(tr("nav.vendor_risk"), tr("vr.subtitle"), "vendor_risk")
    _score_help()

    try:
        rows = ctx.repo.vendor_risk_scored()
    except RepoError as exc:
        _fail(exc)
        return

    if not rows:
        st.info(tr("vr.empty"), icon=":material/store:")
        return

    with st.container(border=True):
        h, tip = st.columns([10, 1], vertical_alignment="center")
        h.markdown(f"**{tr('onboard.box.vr_filters')}**")
        with tip:
            onboarding.section_tip("vr_filters")
        f1, f2 = st.columns([1, 2], vertical_alignment="bottom")
        level = f1.selectbox(
            tr("vr.filter.level"),
            ["all", *[lv.value for lv in RiskLevel]],
            format_func=lambda v: tr("vr.filter.all_levels") if v == "all" else risk_level_label(v),
            help=tr("help.vr.level"),
        )
        query = f2.text_input(
            tr("vr.filter.search"),
            value="",
            placeholder=tr("vr.filter.search_ph"),
            help=tr("help.vr.search"),
        )
    filtered = filter_vendors(rows, level=level, query=query)
    _overview_kpis(filtered, ctx.lang)
    if not filtered:
        st.info(tr("vr.filter.empty"), icon=":material/search_off:")
        return

    _render_table(filtered, ctx.lang)

    choice = st.selectbox(
        tr("vr.select_vendor"),
        filtered,
        format_func=lambda r: (
            f"{r.label(ctx.lang)} · {risk_level_label(r.risk_level)} · "
            f"{tr('vr.col.risk_score')} {r.risk_score}"
        ),
        key="vr-vendor-pick",
        help=tr("help.vr.select"),
    )
    if choice:
        st.divider()
        _drill_down(ctx, choice)
