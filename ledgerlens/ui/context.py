from dataclasses import dataclass

import streamlit as st

from ..config import AppConfig
from ..i18n import t
from ..models import Profile, Role
from ..repo import Repo


@dataclass
class Ctx:
    cfg: AppConfig
    repo: Repo
    profile: Profile
    lang: str


def current_lang() -> str:
    return st.session_state.get("lang", "en")


def tr(key: str, **kwargs: object) -> str:
    return t(key, current_lang(), **kwargs)


APPROVER_ROLES = {Role.approver, Role.finance_manager, Role.admin}
UPLOAD_ROLES = {Role.ap_clerk, Role.admin}
AUDIT_ROLES = {Role.admin, Role.finance_manager}
VENDOR_RISK_ROLES = {Role.finance_manager, Role.admin, Role.buyer, Role.approver}
