import json

import streamlit as st

from ..models import Role
from ..repo import RepoError
from . import onboarding
from .context import Ctx, tr

PURPOSES = ("processing_invoices", "llm_processing", "analytics")
REQUEST_TYPES = ("access", "correct", "delete")


def _fail(exc: RepoError) -> None:
    st.error(tr("action.failed"))
    st.caption(exc.message)


def render(ctx: Ctx) -> None:
    repo = ctx.repo
    onboarding.heading_with_tip(tr("privacy.title"), tr("privacy.subtitle"), "privacy")

    st.subheader(tr("privacy.consents"))
    active = {c.purpose: c for c in repo.consents() if c.withdrawn_at is None}
    for purpose in PURPOSES:
        a, b = st.columns([3, 1], vertical_alignment="center")
        a.write(tr(f"privacy.purpose.{purpose}"))
        try:
            if purpose in active:
                if b.button(tr("privacy.withdraw"), key=f"w-{purpose}"):
                    repo.withdraw_consent(active[purpose].id)
                    st.rerun()
            elif b.button(tr("privacy.grant"), key=f"g-{purpose}"):
                repo.grant_consent(ctx.profile.id, purpose)
                st.rerun()
        except RepoError as exc:
            _fail(exc)

    st.subheader(tr("privacy.export"))
    try:
        data = json.dumps(repo.export_my_data(), indent=2, default=str, ensure_ascii=False)
        st.download_button(tr("privacy.download"), data, file_name="my-data.json", mime="application/json")
    except RepoError as exc:
        _fail(exc)

    st.subheader(tr("privacy.requests"))
    kind = st.selectbox(
        tr("privacy.new_request"),
        REQUEST_TYPES,
        format_func=lambda k: tr(f"privacy.req.{k}"),
        help=tr("help.privacy.request"),
    )
    if st.button(tr("privacy.submit")):
        try:
            repo.create_data_request(ctx.profile.id, kind)
            st.rerun()
        except RepoError as exc:
            _fail(exc)
    for r in repo.data_requests():
        st.write(
            f"{tr(f'privacy.req.{r.type}')} - {r.status} - "
            f"{tr('privacy.due')}: {r.due_at.date().isoformat()}"
        )

    if ctx.profile.role == Role.admin:
        st.subheader(tr("privacy.retention"))
        if st.button(tr("privacy.purge")):
            try:
                res = repo.purge_expired()
                st.success(
                    tr(
                        "privacy.purged",
                        inv=res.get("invoices_anonymized", 0),
                        log=res.get("access_log_deleted", 0),
                    )
                )
            except RepoError as exc:
                _fail(exc)
