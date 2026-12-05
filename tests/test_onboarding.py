"""Onboarding tour keys and tip helpers (no Streamlit session required for catalog checks)."""

from ledgerlens.i18n import catalog, t
from ledgerlens.ui import onboarding


def test_tour_and_tip_keys_exist_in_both_locales():
    en, ar = catalog("en"), catalog("ar")
    for key in onboarding.TOUR_KEYS:
        assert f"onboard.tour.{key}.title" in en
        assert f"onboard.tour.{key}.body" in en
        assert en[f"onboard.tour.{key}.title"].strip()
        assert ar[f"onboard.tour.{key}.body"].strip()
    for page in (
        "dashboard",
        "upload",
        "queue",
        "vendor_risk",
        "audit",
        "privacy",
        "rates",
        "auto_approve",
        "upload_steps",
        "queue_filters",
        "vr_filters",
        "aa_policy",
    ):
        assert f"onboard.tip.{page}" in en
        assert f"onboard.tip.{page}.title" in en
        assert f"onboard.tip.{page}" in ar
        assert f"onboard.tip.{page}.title" in ar


def test_tour_copy_differs_by_language():
    assert t("onboard.tour.welcome.title", "en") != t("onboard.tour.welcome.title", "ar")
    assert "LedgerLens" in t("onboard.tour.welcome.body", "en")
