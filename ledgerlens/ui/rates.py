"""Admin-only manual exchange-rate editor (writes to exchange_rates via supabase-py)."""

from __future__ import annotations

import streamlit as st

from ..models import Role
from ..money import fmt_money_locale, to_wire
from ..repo import RepoError
from . import onboarding
from .context import Ctx, tr


def render(ctx: Ctx) -> None:
    onboarding.heading_with_tip(tr("rates.title"), tr("rates.subtitle"), "rates")
    if ctx.profile.role != Role.admin:
        st.error(tr("action.failed"))
        return

    st.warning(tr("rates.warning"), icon=":material/warning:")
    try:
        rows = ctx.repo.list_exchange_rates()
    except RepoError as exc:
        st.error(tr("action.failed"))
        st.caption(exc.message)
        return

    if rows:
        for r in rows:
            updated = r.updated_at.isoformat(timespec="seconds") if r.updated_at else "-"
            st.write(
                f"**{r.currency}** · {fmt_money_locale(r.rate_to_sar, ctx.lang)} "
                f"· {tr('rates.updated')}: {updated}"
                + (f" · {r.note}" if r.note else "")
            )

    with st.form("fx-rate"):
        c1, c2 = st.columns(2)
        currency = c1.text_input(
            tr("rates.currency"), value="USD", help=tr("help.rates.currency")
        ).strip().upper()
        rate = c2.text_input(tr("rates.rate"), value="3.75", help=tr("help.rates.rate"))
        note = st.text_input(tr("rates.note"), value="")
        save = st.form_submit_button(tr("rates.save"), type="primary")
    if save:
        try:
            # Validate as money string; DB trigger / column owns SAR conversion for invoices.
            from ledgerlens.money import money

            wire = to_wire(money(rate))
            assert wire is not None
            ctx.repo.upsert_exchange_rate(currency, wire, note or None)
            st.success(tr("rates.saved", currency=currency))
            st.rerun()
        except (RepoError, ValueError, AssertionError) as exc:
            st.error(tr("action.failed"))
            st.caption(getattr(exc, "message", str(exc)))
