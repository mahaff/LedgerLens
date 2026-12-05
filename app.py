"""LedgerLens Streamlit entry point. Run: streamlit run app.py"""

import streamlit as st

from ledgerlens import auth
from ledgerlens.config import ConfigError, load_config
from ledgerlens.i18n import SUPPORTED, t
from ledgerlens.repo import Repo
from ledgerlens.models import Role
from ledgerlens.ui import audit, auto_approve, dashboard, onboarding, privacy, queue, rates, theme, upload, vendor_risk
from ledgerlens.ui.context import AUDIT_ROLES, UPLOAD_ROLES, VENDOR_RISK_ROLES, Ctx, tr

st.set_page_config(
    page_title="LedgerLens",
    page_icon=":material/account_balance:",
    layout="wide",
    initial_sidebar_state="expanded",
)

try:
    cfg = load_config()
except ConfigError as exc:
    st.error(t("config.missing", "en", names=", ".join(exc.missing)))
    st.stop()

st.session_state.setdefault("lang", cfg.default_lang)
lang = st.sidebar.segmented_control(
    "Language / اللغة",
    SUPPORTED,
    default=st.session_state["lang"],
    format_func=lambda code: {"en": "English", "ar": "العربية"}[code],
    label_visibility="collapsed",
    key="lang_control",
)
if lang:
    st.session_state["lang"] = lang
lang = st.session_state["lang"]
theme.apply_shell(lang)

# Recreate the client when the configured URL changes (avoids a stale bad client in session).
_client_key = ("sb", cfg.supabase_url)
if st.session_state.get("_sb_key") != _client_key:
    try:
        st.session_state["sb"] = auth.new_client(cfg)
        st.session_state["_sb_key"] = _client_key
    except Exception as exc:
        st.error(f"Supabase client failed: {exc}")
        st.caption("Fix SUPABASE_URL / SUPABASE_ANON_KEY (or SUPABASE_PUBLISHABLE_KEY) in .env, then restart.")
        st.caption(f"Loaded URL shape: {auth.describe_url(cfg.supabase_url)}")
        st.caption("Run with: .\\.venv\\Scripts\\streamlit.exe run app.py")
        st.stop()
client = st.session_state["sb"]

profile = st.session_state.get("profile")
if profile is None:
    left, mid, right = st.columns([1, 1.15, 1])
    with mid:
        theme.brand_mark(login=True)
        st.html(f'<p class="ll-lede">{tr("app.tagline")}</p>')
        sign_in_tab, sign_up_tab = st.tabs(
            [f":material/login: {tr('auth.sign_in')}", f":material/person_add: {tr('auth.sign_up')}"]
        )

        with sign_in_tab:
            with st.form("login"):
                email = st.text_input(tr("auth.email"), key="login_email")
                password = st.text_input(tr("auth.password"), type="password", key="login_password")
                go = st.form_submit_button(tr("auth.sign_in"), type="primary", width="stretch")
            if go:
                try:
                    st.session_state["profile"] = auth.sign_in(client, email, password)
                    st.rerun()
                except Exception as exc:
                    st.error(tr("auth.failed"))
                    detail = str(exc).strip()
                    if detail and detail not in {"sign_in_failed"}:
                        st.caption(detail)

        with sign_up_tab:
            st.caption(tr("auth.sign_up_hint"))
            with st.form("signup"):
                full_name = st.text_input(tr("auth.full_name"), key="signup_name")
                email = st.text_input(tr("auth.email"), key="signup_email")
                password = st.text_input(tr("auth.password"), type="password", key="signup_password")
                password2 = st.text_input(
                    tr("auth.password_confirm"), type="password", key="signup_password2"
                )
                create = st.form_submit_button(tr("auth.sign_up"), type="primary", width="stretch")
            if create:
                if password != password2:
                    st.error(tr("auth.password_mismatch"))
                else:
                    try:
                        st.session_state["profile"] = auth.sign_up(client, email, password, full_name)
                        st.rerun()
                    except auth.EmailConfirmationRequired as exc:
                        st.error(tr("auth.confirm_email_blocked"))
                        st.warning(str(exc))
                        link = auth.providers_url(client)
                        if link:
                            st.link_button(tr("auth.open_providers"), link, type="primary")
                    except Exception as exc:
                        st.error(tr("auth.sign_up_failed"))
                        detail = str(exc).strip()
                        if detail == "password_too_short":
                            st.caption(tr("auth.password_too_short"))
                        elif detail and detail != "sign_up_failed":
                            st.caption(detail)
    st.stop()

ctx = Ctx(cfg=cfg, repo=Repo(client), profile=profile, lang=lang)
onboarding.init()

NAV_ICON = {
    "dashboard": ":material/space_dashboard:",
    "upload": ":material/upload_file:",
    "queue": ":material/inbox:",
    "audit": ":material/history:",
    "privacy": ":material/shield_lock:",
    "rates": ":material/currency_exchange:",
    "vendor_risk": ":material/storefront:",
    "auto_approve": ":material/verified_user:",
}

pages = ["dashboard", "queue"]
if profile.role in UPLOAD_ROLES:
    pages.insert(1, "upload")
if profile.role in VENDOR_RISK_ROLES:
    pages.append("vendor_risk")
if profile.role in AUDIT_ROLES:
    pages.append("audit")
pages.append("privacy")
if profile.role == Role.admin:
    pages.append("rates")
    pages.append("auto_approve")

with st.sidebar:
    theme.sidebar_brand(
        profile.full_name or "-",
        tr(f"role.{profile.role.value}"),
    )
    page = st.radio(
        tr("nav.label"),
        pages,
        format_func=lambda p: f"{NAV_ICON[p]}  {tr(f'nav.{p}')}",
        label_visibility="collapsed",
    )
    st.divider()
    onboarding.sidebar_controls()
    if st.button(f":material/logout: {tr('auth.sign_out')}", width="stretch"):
        auth.sign_out(client)
        st.session_state.clear()
        st.rerun()

{
    "dashboard": dashboard.render,
    "upload": upload.render,
    "queue": queue.render,
    "vendor_risk": vendor_risk.render,
    "audit": audit.render,
    "privacy": privacy.render,
    "rates": rates.render,
    "auto_approve": auto_approve.render,
}[page](ctx)
