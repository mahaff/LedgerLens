"""Pure label helpers shared by upload, queue, and detail (testable without Streamlit)."""

from __future__ import annotations

from ledgerlens.i18n import t
from ledgerlens.models import RouteOutcome


def auto_approved_badge(lang: str) -> str:
    """Visible auto-approved badge: icon + translated text (never colour alone)."""
    return f":material/verified: {t('detail.auto_approved', lang)}"


def route_outcome_label(route: RouteOutcome, lang: str) -> str:
    """Final route line after pipeline: auto-approve policy beats assigned role."""
    if route.auto_approved:
        return t("upload.auto_approved_route", lang)
    return t(f"status.{route.status.value}", lang)


def format_auto_approve_audit(after_data: dict | None, lang: str) -> str:
    data = after_data or {}
    return t(
        "detail.auto_approve_audit",
        lang,
        amount_sar=data.get("amount_sar", "-"),
        limit_sar=data.get("limit_sar", "-"),
        vendor_history=data.get("vendor_history", "-"),
        vendor_risk=data.get("vendor_risk", "-"),
    )
