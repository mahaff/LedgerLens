"""Visual shell: direction, brand chrome, and KPI strip.

Streamlit owns the document; we set ``dir``/``lang``, then layer a finance-desk
look (ink navy + brass) so the app does not read as default Streamlit chrome.
"""

from __future__ import annotations

from html import escape

import streamlit as st

from ..i18n import direction

# Ink navy / paper / brass — no purple, no green.
_CSS = """
<style>
  .stApp {
    background:
      radial-gradient(1200px 600px at 8% -10%, rgba(26,58,82,0.10), transparent 55%),
      radial-gradient(900px 500px at 100% 0%, rgba(154,123,79,0.12), transparent 50%),
      linear-gradient(180deg, #E8ECF1 0%, #EEF1F5 40%, #F5F7FA 100%);
  }
  [data-testid="stHeader"] {
    background: transparent;
  }
  [data-testid="stToolbar"] { visibility: hidden; height: 0; }
  footer { visibility: hidden; }
  .block-container {
    max-width: 1180px;
    padding-top: 1.5rem;
  }
  .stApp, .stMarkdown, [data-testid="stMetric"], label, p, span {
    text-align: start;
  }
  [data-testid="stSidebar"] {
    background:
      linear-gradient(185deg, #0E1C28 0%, #132433 55%, #0B1620 100%);
  }
  [data-testid="stSidebar"] .stRadio > div {
    padding-inline-start: .15rem;
    gap: .35rem;
  }
  [data-testid="stSidebar"] label {
    letter-spacing: 0.01em;
  }
  div[data-testid="stForm"] {
    background: rgba(255,255,255,0.92);
    border: 1px solid #C9D2DC;
    border-radius: 1rem;
    padding: 1.25rem 1.35rem 1.1rem;
    box-shadow: 0 18px 40px rgba(14,28,40,0.06);
  }
  .ll-brand {
    font-family: Syne, sans-serif;
    font-weight: 800;
    font-size: clamp(2.4rem, 4vw, 3.4rem);
    letter-spacing: -0.03em;
    color: #0E1C28;
    line-height: 1.05;
    margin: 0 0 .35rem;
  }
  .ll-brand span { color: #9A7B4F; }
  .ll-kicker {
    font-family: Figtree, sans-serif;
    font-size: .78rem;
    font-weight: 600;
    letter-spacing: 0.14em;
    text-transform: uppercase;
    color: #9A7B4F;
    margin: 0 0 .55rem;
  }
  .ll-lede {
    font-family: Figtree, sans-serif;
    font-size: 1.05rem;
    color: #475467;
    max-width: 34rem;
    margin: 0 0 1.4rem;
    line-height: 1.5;
  }
  .ll-page-title {
    font-family: Syne, sans-serif;
    font-weight: 700;
    font-size: 1.75rem;
    letter-spacing: -0.02em;
    color: #0E1C28;
    margin: 0 0 .15rem;
  }
  .ll-page-sub {
    font-family: Figtree, sans-serif;
    color: #667085;
    margin: 0 0 1.25rem;
    font-size: 0.98rem;
  }
  .ll-side-brand {
    font-family: Syne, sans-serif;
    font-weight: 700;
    font-size: 1.35rem;
    color: #F5F7FA;
    letter-spacing: -0.02em;
    margin: 0.2rem 0 0.15rem;
  }
  .ll-side-brand span { color: #C4A574; }
  .ll-side-meta {
    font-family: Figtree, sans-serif;
    font-size: 0.82rem;
    color: #98A2B3;
    margin: 0 0 1rem;
    line-height: 1.45;
  }
  .ll-badge {
    display: inline-block;
    padding-inline: .55rem;
    margin-inline-end: .3rem;
    border-radius: .4rem;
    background: #E8EEF4;
    color: #1A3A52;
    font-size: .75rem;
    font-weight: 600;
  }
  @keyframes ll-rise {
    from { opacity: 0; transform: translateY(10px); }
    to { opacity: 1; transform: translateY(0); }
  }
  .ll-brand, .ll-lede, div[data-testid="stForm"] {
    animation: ll-rise .55s ease-out both;
  }
  .ll-lede { animation-delay: .06s; }
  div[data-testid="stForm"] { animation-delay: .12s; }
</style>
"""


def apply_shell(lang: str) -> None:
    """Document direction + global visual shell."""
    d = direction(lang)
    st.html(
        "<script>"
        "const r=document.documentElement;"
        f"r.setAttribute('dir','{d}');r.setAttribute('lang','{lang}');"
        "</script>",
        unsafe_allow_javascript=True,
    )
    st.html(_CSS)


def apply_direction(lang: str) -> None:
    """Back-compat alias used by older call sites."""
    apply_shell(lang)


def brand_mark(*, login: bool = False) -> None:
    """Hero brand for the auth screen, or a quieter mark for signed-in pages."""
    if login:
        st.html(
            '<p class="ll-kicker">Saudi AP · three-way match</p>'
            '<p class="ll-brand">Ledger<span>Lens</span></p>'
        )
    else:
        st.html('<p class="ll-page-title">Ledger<span style="color:#9A7B4F">Lens</span></p>')


def page_heading(title: str, subtitle: str | None = None) -> None:
    st.html(f'<p class="ll-page-title">{escape(title)}</p>')
    if subtitle:
        st.html(f'<p class="ll-page-sub">{escape(subtitle)}</p>')


def sidebar_brand(name: str, role: str) -> None:
    st.html(
        '<p class="ll-side-brand">Ledger<span>Lens</span></p>'
        f'<p class="ll-side-meta">{escape(name)} · {escape(role)}</p>'
    )


def kpi_cards(items: list[tuple[str, str]], lang: str) -> None:
    d = direction(lang)
    cards = "".join(
        '<div style="border-radius:0.9rem;background:#fff;border:1px solid #C9D2DC;'
        "border-inline-start:4px solid #1A3A52;padding:0.95rem 1.05rem;text-align:start;"
        'box-shadow:0 10px 28px rgba(14,28,40,0.05);animation:ll-rise .5s ease both">'
        f'<div style="font:600 0.72rem Figtree,sans-serif;letter-spacing:0.08em;'
        f'text-transform:uppercase;color:#667085">{escape(label)}</div>'
        f'<div style="font:700 1.55rem Syne,sans-serif;color:#0E1C28;margin-top:0.25rem;'
        f'letter-spacing:-0.02em">{escape(value)}</div></div>'
        for label, value in items
    )
    page = (
        f'<!doctype html><html dir="{d}" lang="{lang}"><head><meta charset="utf-8">'
        "<style>"
        "@import url('https://fonts.googleapis.com/css2?family=Figtree:wght@600&family=Syne:wght@700&display=swap');"
        "body{margin:0;background:transparent;font-family:Figtree,sans-serif}"
        ".grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:0.75rem}"
        "@media(min-width:900px){.grid{grid-template-columns:repeat(5,minmax(0,1fr))}}"
        "@keyframes ll-rise{from{opacity:0;transform:translateY(8px)}to{opacity:1;transform:none}}"
        "</style></head><body><div class='grid'>"
        f"{cards}</div></body></html>"
    )
    st.iframe(page, height=118, alt="KPI summary cards")
