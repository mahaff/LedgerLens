import json

import pandas as pd
import streamlit as st

from ..repo import RepoError
from . import onboarding
from .context import Ctx, tr

ENTITIES = ("", "invoices", "exceptions", "vendors", "purchase_orders", "approval_rules", "profiles", "consents", "data_requests")


def render(ctx: Ctx) -> None:
    onboarding.heading_with_tip(tr("audit.title"), tr("audit.subtitle"), "audit")
    entity = st.selectbox(
        tr("audit.entity"),
        ENTITIES,
        format_func=lambda e: tr("audit.all") if not e else e,
        help=tr("help.audit.entity"),
    )
    try:
        rows = ctx.repo.audit_log(entity or None)
    except RepoError as exc:
        st.error(tr("action.failed"))
        st.caption(exc.message)
        return
    if not rows:
        st.info(tr("audit.empty"), icon=":material/history:")
    else:
        st.dataframe(
            pd.DataFrame(
                {
                    tr("audit.col.id"): [r.id for r in rows],
                    tr("audit.col.at"): [r.at.isoformat(timespec="seconds") for r in rows],
                    tr("audit.col.actor"): [str(r.actor_id or "-") for r in rows],
                    tr("audit.col.action"): [r.action for r in rows],
                    tr("audit.col.entity"): [r.entity for r in rows],
                    tr("audit.col.entity_id"): [str(r.entity_id or "-") for r in rows],
                    tr("audit.col.after"): [json.dumps(r.after_data, default=str)[:200] if r.after_data else "" for r in rows],
                }
            ),
            hide_index=True,
            width="stretch",
        )

    st.subheader(tr("audit.chain"))
    if st.button(tr("audit.verify_chain"), help=tr("help.audit.verify")):
        try:
            result = ctx.repo.verify_chain()
        except RepoError as exc:
            st.error(tr("action.failed"))
            st.caption(exc.message)
            return
        bad = [r["icv"] for r in result if not r.get("ok")]
        if not result:
            st.info(tr("audit.chain_empty"))
        elif bad:
            st.error(tr("audit.chain_broken", icvs=", ".join(map(str, bad))))
        else:
            st.success(tr("audit.chain_ok", n=len(result)))
