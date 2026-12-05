"""Admin auto-approve policy editor (settings table only; routing stays in SQL)."""

from __future__ import annotations

import streamlit as st

from ..models import Role
from ..money import money, to_wire
from ..repo import RepoError
from . import onboarding
from .context import Ctx, tr

SETTING_ENABLED = "auto_approve_enabled"
SETTING_MAX_SAR = "auto_approve_max_sar"
SETTING_MIN_HISTORY = "auto_approve_min_history"


def render(ctx: Ctx) -> None:
    onboarding.heading_with_tip(tr("nav.auto_approve"), tr("aa.subtitle"), "auto_approve")
    if ctx.profile.role != Role.admin:
        st.error(tr("action.failed"))
        return

    st.warning(tr("aa.warning"), icon=":material/warning:")

    try:
        policy = ctx.repo.auto_approve_policy()
    except RepoError as exc:
        st.error(tr("action.failed"))
        st.caption(exc.message)
        return

    enabled = policy[SETTING_ENABLED].strip().lower() == "true"
    max_sar = policy[SETTING_MAX_SAR]
    min_history = policy[SETTING_MIN_HISTORY]

    st.markdown(tr("aa.rules", n=min_history or "N", limit=max_sar or "0"))

    with st.container(border=True):
        h, tip = st.columns([10, 1], vertical_alignment="center")
        h.markdown(f"**{tr('onboard.box.aa_policy')}**")
        with tip:
            onboarding.section_tip("aa_policy")
        with st.form("auto-approve-policy"):
            new_enabled = st.toggle(tr("aa.enabled"), value=enabled, help=tr("help.aa.enabled"))
            c1, c2 = st.columns(2)
            new_max = c1.text_input(
                tr("aa.max_sar"), value=str(max_sar), help=tr("help.aa.max_sar")
            )
            new_hist = c2.number_input(
                tr("aa.min_history"),
                min_value=0,
                step=1,
                value=int(min_history) if str(min_history).isdigit() else 0,
                help=tr("help.aa.min_history"),
            )
            save = st.form_submit_button(tr("aa.save"), type="primary")

    if not save:
        return

    try:
        wire = to_wire(money(new_max))
        assert wire is not None
        ctx.repo.set_setting(SETTING_ENABLED, "true" if new_enabled else "false")
        ctx.repo.set_setting(SETTING_MAX_SAR, wire)
        ctx.repo.set_setting(SETTING_MIN_HISTORY, str(int(new_hist)))
        st.success(tr("aa.saved"))
        st.rerun()
    except (RepoError, ValueError, AssertionError) as exc:
        st.error(tr("action.failed"))
        st.caption(getattr(exc, "message", str(exc)))
