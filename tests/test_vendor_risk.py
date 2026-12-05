"""Vendor risk page helpers and empty/table behaviour (mocked; no network/DB)."""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pandas as pd

from ledgerlens.i18n import t
from ledgerlens.models import RiskLevel, VendorRiskRow
from ledgerlens.ui import vendor_risk as vr


def _row(
    *,
    name: str,
    name_ar: str | None = None,
    level: RiskLevel = RiskLevel.low,
    score: str = "10",
    spend: str = "100.00",
    invoices: int = 1,
    open_ex: int = 0,
    dups: int = 0,
    iban: int = 0,
    rate: str | None = "0",
) -> VendorRiskRow:
    return VendorRiskRow(
        vendor_id=uuid4(),
        name=name,
        name_ar=name_ar,
        invoice_count=invoices,
        net_spend_sar=Decimal(spend),
        exception_rate_pct=None if rate is None else Decimal(rate),
        open_exceptions=open_ex,
        duplicate_flags=dups,
        iban_changes=iban,
        risk_score=Decimal(score),
        risk_level=level,
    )


SAMPLE = [
    _row(name="Acme High", name_ar="اكمي مرتفع", level=RiskLevel.high, score="72", spend="5000.00"),
    _row(name="Beta Mid", name_ar="بيتا متوسط", level=RiskLevel.medium, score="40", spend="2000.00"),
    _row(name="Cedar Low", name_ar="سيدار منخفض", level=RiskLevel.low, score="5", spend="100.00"),
]


def test_filter_by_risk_level():
    assert [r.name for r in vr.filter_vendors(SAMPLE, level="high")] == ["Acme High"]
    assert [r.name for r in vr.filter_vendors(SAMPLE, level="medium")] == ["Beta Mid"]
    assert len(vr.filter_vendors(SAMPLE, level="all")) == 3
    assert len(vr.filter_vendors(SAMPLE, level=None)) == 3


def test_filter_by_name_search_en_and_ar():
    assert [r.name for r in vr.filter_vendors(SAMPLE, query="acme")] == ["Acme High"]
    assert [r.name for r in vr.filter_vendors(SAMPLE, query="بيتا")] == ["Beta Mid"]
    assert [r.name for r in vr.filter_vendors(SAMPLE, query="MID")] == ["Beta Mid"]
    assert vr.filter_vendors(SAMPLE, query="zzz") == []


def test_filter_level_and_search_combined():
    assert vr.filter_vendors(SAMPLE, level="high", query="beta") == []
    assert [r.name for r in vr.filter_vendors(SAMPLE, level="high", query="acme")] == ["Acme High"]


def test_filter_empty_input():
    assert vr.filter_vendors([], level="high", query="x") == []


def test_risk_level_label_is_text_plus_icon(monkeypatch):
    monkeypatch.setattr(vr, "tr", lambda key, **kw: t(key, "en", **kw))
    for level in RiskLevel:
        label = vr.risk_level_label(level)
        assert ":material/" in label
        assert t(f"risk.level.{level.value}", "en") in label


def test_table_columns_sorted_by_score_desc(monkeypatch):
    """Overview table uses filtered rows as given (repo already sorts); columns match spec."""
    monkeypatch.setattr(vr, "tr", lambda key, **kw: t(key, "en", **kw))
    captured: list[pd.DataFrame] = []

    def fake_dataframe(frame, **_kwargs):
        captured.append(frame)

    monkeypatch.setattr(vr.st, "dataframe", fake_dataframe)
    ordered = sorted(SAMPLE, key=lambda r: r.risk_score, reverse=True)
    vr._render_table(ordered, "en")
    assert len(captured) == 1
    frame = captured[0]
    assert list(frame.columns) == [
        t("vr.col.name", "en"),
        t("vr.col.invoice_count", "en"),
        t("vr.col.net_spend_sar", "en"),
        t("vr.col.exception_rate_pct", "en"),
        t("vr.col.open_exceptions", "en"),
        t("vr.col.duplicate_flags", "en"),
        t("vr.col.iban_changes", "en"),
        t("vr.col.risk_score", "en"),
        t("vr.col.risk_level", "en"),
    ]
    assert list(frame[t("vr.col.name", "en")]) == ["Acme High", "Beta Mid", "Cedar Low"]
    assert list(frame[t("vr.col.risk_score", "en")]) == ["72", "40", "5"]
    levels = list(frame[t("vr.col.risk_level", "en")])
    assert all(":material/" in cell for cell in levels)
    assert t("risk.level.high", "en") in levels[0]


def test_table_uses_arabic_name_when_lang_ar(monkeypatch):
    monkeypatch.setattr(vr, "tr", lambda key, **kw: t(key, "ar", **kw))
    captured: list[pd.DataFrame] = []
    monkeypatch.setattr(vr.st, "dataframe", lambda frame, **_k: captured.append(frame))
    vr._render_table(SAMPLE[:1], "ar")
    assert captured[0][t("vr.col.name", "ar")].iloc[0] == "اكمي مرتفع"


def test_render_empty_state(monkeypatch):
    infos: list[str] = []
    monkeypatch.setattr(vr, "tr", lambda key, **kw: t(key, "en", **kw))
    monkeypatch.setattr(vr, "page_heading", lambda *a, **k: None)
    monkeypatch.setattr(vr, "_score_help", lambda: None)
    monkeypatch.setattr(vr.st, "info", lambda msg, **k: infos.append(msg))

    repo = SimpleNamespace(vendor_risk_scored=lambda: [])
    ctx = SimpleNamespace(repo=repo, lang="en", profile=None, cfg=None)
    vr.render(ctx)  # type: ignore[arg-type]
    assert infos == [t("vr.empty", "en")]


def test_render_filter_empty_state(monkeypatch):
    infos: list[str] = []
    monkeypatch.setattr(vr, "tr", lambda key, **kw: t(key, "en", **kw))
    monkeypatch.setattr(vr, "page_heading", lambda *a, **k: None)
    monkeypatch.setattr(vr, "_score_help", lambda: None)
    monkeypatch.setattr(vr, "_overview_kpis", lambda *a, **k: None)
    monkeypatch.setattr(vr.st, "info", lambda msg, **k: infos.append(msg))
    f1 = SimpleNamespace(selectbox=lambda *a, **k: "high")
    f2 = SimpleNamespace(text_input=lambda *a, **k: "zzz-no-match")
    monkeypatch.setattr(vr.st, "columns", lambda *a, **k: (f1, f2))

    repo = SimpleNamespace(vendor_risk_scored=lambda: SAMPLE)
    ctx = SimpleNamespace(repo=repo, lang="en", profile=None, cfg=None)
    vr.render(ctx)  # type: ignore[arg-type]
    assert infos == [t("vr.filter.empty", "en")]


def test_vendor_label_prefers_arabic():
    row = _row(name="Acme", name_ar="اكمي")
    assert row.label("ar") == "اكمي"
    assert row.label("en") == "Acme"
