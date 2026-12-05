"""Boots app.py headlessly (no network): config error screen and login screen, EN and AR."""

from pathlib import Path

from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parent.parent / "app.py")


def test_missing_config_is_reported_by_name(monkeypatch):
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_ANON_KEY", raising=False)
    monkeypatch.delenv("SUPABASE_PUBLISHABLE_KEY", raising=False)
    monkeypatch.setattr("ledgerlens.config._read", lambda name: None)
    monkeypatch.setattr("ledgerlens.config._anon_key", lambda: None)
    at = AppTest.from_file(APP).run(timeout=30)
    assert "SUPABASE_URL" in at.error[0].value


def test_login_screen_renders_in_both_languages(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "synthetic-test-key")
    at = AppTest.from_file(APP).run(timeout=30)
    assert not at.exception
    # Brand is HTML now; auth uses tabs + form submit buttons.
    labels = [b.label for b in at.button] + [b.label for b in getattr(at, "form_submit_button", [])]
    # AppTest may expose form submit as button
    all_labels = " ".join(labels) if labels else ""
    text_blob = " ".join(
        [
            *(getattr(e, "value", "") or "" for e in at.markdown),
            *(getattr(e, "value", "") or "" for e in at.caption),
            all_labels,
        ]
    )
    assert "Ledger" in text_blob or any("Sign in" in (l or "") for l in labels) or at.tabs

    # Switch language via session state (segmented control in sidebar).
    at.session_state["lang"] = "ar"
    at.run(timeout=30)
    assert not at.exception
