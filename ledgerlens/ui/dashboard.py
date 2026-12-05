import pandas as pd
import streamlit as st

from ..money import fmt_money_locale
from . import onboarding
from .context import Ctx, tr
from .theme import kpi_cards


def render(ctx: Ctx) -> None:
    onboarding.heading_with_tip(tr("nav.dashboard"), tr("dash.subtitle"), "dashboard")
    k = ctx.repo.kpis()
    pct = "-" if k.auto_matched_pct is None else f"{k.auto_matched_pct}%"
    hours = "-" if k.avg_hours_to_approve is None else f"{k.avg_hours_to_approve}"
    touchless = "-" if k.touchless_rate_pct is None else f"{k.touchless_rate_pct}%"
    # KPI money is SAR (DB view); format with locale helpers.
    kpi_cards(
        [
            (tr("kpi.processed"), str(k.processed)),
            (tr("kpi.auto_matched"), pct),
            (tr("kpi.touchless"), touchless),
            (tr("kpi.in_queue"), str(k.in_queue)),
            (tr("kpi.avg_hours"), hours),
            (
                tr("kpi.money_flagged"),
                f"{fmt_money_locale(k.money_flagged, ctx.lang)} {tr('common.sar')}",
            ),
        ],
        ctx.lang,
    )

    st.subheader(tr("dash.exceptions_by_type"))
    stats = ctx.repo.exceptions_by_type()
    if not stats:
        st.info(tr("dash.no_data"), icon=":material/info:")
        return
    df = pd.DataFrame(
        {
            tr("dash.total"): [s.total for s in stats],
            tr("dash.open"): [s.open for s in stats],
        },
        index=[tr(f"etype.{s.type.value}") for s in stats],
    )
    st.bar_chart(df)
