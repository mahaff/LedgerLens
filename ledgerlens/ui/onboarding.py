"""Info popovers + sidebar guide. No modal overlay — click an info control to open a tip box."""

from __future__ import annotations

import streamlit as st

from .context import tr
from .theme import page_heading

STEP = "onboarding_step"
SEEN = "onboarding_seen"

TOUR_KEYS = (
    "welcome",
    "flow",
    "upload",
    "queue",
    "approve",
    "vendor_risk",
    "dashboard",
    "privacy",
)


def init() -> None:
    st.session_state.setdefault(SEEN, False)
    st.session_state.setdefault(STEP, 0)


def _clamp_step(value: int) -> int:
    return max(0, min(int(value), len(TOUR_KEYS) - 1))


def _set_step(value: int) -> None:
    st.session_state[STEP] = _clamp_step(value)


def _jump_changed() -> None:
    st.session_state[STEP] = _clamp_step(st.session_state.get("onboard-jump", 0))


def info_popover(
    tip_key: str,
    *,
    title: str | None = None,
    widget_key: str | None = None,
) -> None:
    """Small info control that opens a popover box with help text (always available)."""
    label = title or tr(f"onboard.tip.{tip_key}.title")
    body = tr(f"onboard.tip.{tip_key}")
    with st.popover(
        ":material/info:",
        help=tr("onboard.open_tip"),
        type="tertiary",
        key=widget_key or f"tip-{tip_key}",
    ):
        st.markdown(f"**{label}**")
        st.write(body)


def heading_with_tip(title: str, subtitle: str | None, tip_key: str) -> None:
    """Page title row with an info popover aligned to the heading."""
    left, right = st.columns([12, 1], vertical_alignment="top")
    with left:
        page_heading(title, subtitle)
    with right:
        info_popover(tip_key, title=title, widget_key=f"page-tip-{tip_key}")


def page_tip(page: str) -> None:
    """Back-compat: pages that still call page_tip after their own heading."""
    info_popover(page, widget_key=f"legacy-tip-{page}")


def section_tip(tip_key: str, *, label: str | None = None) -> None:
    """Info popover for a section / bordered box (label defaults to tip title)."""
    info_popover(tip_key, title=label, widget_key=f"section-tip-{tip_key}")


def sidebar_controls() -> None:
    """Guide lives in a sidebar popover — does not cover the main page."""
    with st.popover(
        f":material/school: {tr('onboard.show')}",
        help=tr("onboard.open_guide"),
        width="stretch",
        key="onboard-guide-pop",
    ):
        step = _clamp_step(st.session_state.get(STEP, 0))
        st.session_state[STEP] = step
        st.session_state["onboard-jump"] = step
        key = TOUR_KEYS[step]

        st.caption(tr("onboard.progress", current=step + 1, total=len(TOUR_KEYS)))
        st.markdown(f"**{tr('onboard.tour_title')}**")
        st.selectbox(
            tr("onboard.steps_label"),
            options=list(range(len(TOUR_KEYS))),
            format_func=lambda i: f"{i + 1}. {tr(f'onboard.tour.{TOUR_KEYS[i]}.title')}",
            key="onboard-jump",
            on_change=_jump_changed,
        )
        st.markdown(f"**{tr(f'onboard.tour.{key}.title')}**")
        st.write(tr(f"onboard.tour.{key}.body"))

        back, nxt = st.columns(2)
        back.button(
            f":material/arrow_back: {tr('onboard.back')}",
            disabled=step == 0,
            width="stretch",
            key="onboard-back",
            on_click=_set_step,
            args=(step - 1,),
        )
        if step < len(TOUR_KEYS) - 1:
            nxt.button(
                f"{tr('onboard.next')} :material/arrow_forward:",
                type="primary",
                width="stretch",
                key="onboard-next",
                on_click=_set_step,
                args=(step + 1,),
            )
        else:
            nxt.button(
                f":material/check: {tr('onboard.done')}",
                type="primary",
                width="stretch",
                key="onboard-done",
                on_click=_mark_seen,
            )


def _mark_seen() -> None:
    st.session_state[SEEN] = True
    st.session_state[STEP] = 0


def render_guide() -> None:
    """No main-column panel — guide is the sidebar popover only."""
    return


def maybe_show_tour() -> None:
    render_guide()
