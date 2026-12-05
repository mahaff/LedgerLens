# LedgerLens

Saudi AP invoice processing: OCR (English + Arabic), three-way match against PO and receipts, exception routing, vendor risk, and an audit trail — with a bilingual Streamlit UI (EN/AR) on Supabase.

> Clear invoices. Match PO, receipt, and tax rules — then route with an audit trail.

## Stack

| Layer | Choice |
| --- | --- |
| UI | Streamlit (`app.py`) |
| API (optional) | FastAPI (`backend/`) |
| Data / auth / storage | Supabase (Postgres, Auth, Storage) — **anon / publishable key only** |
| OCR | Tesseract + Poppler |
| Money | `Decimal` end-to-end (no float money math in app code) |
| Matching / routing / approval | SQL functions & views — Python calls them; it does not reimplement the rules |

## Features

- Upload PDF/image → OCR → review extracted fields → SQL pipeline (match, duplicates, anomalies, ZATCA, currency, route)
- Credit notes and multi-currency (SAR equivalents filled by a DB trigger)
- Queue, invoice detail, approvals, auto-approve policy (admin)
- Vendor risk from scored SQL views
- PDPL consents, data export, audit log
- Onboarding: sidebar guide + ⓘ info popovers on pages/sections

## Prerequisites

- Python **3.11+**
- A Supabase project with the LedgerLens schema / RPCs applied
- [Tesseract](https://github.com/tesseract-ocr/tesseract) with `eng` + `ara` data
- [Poppler](https://poppler.freedesktop.org/) (`pdftoppm`) for PDFs

On Streamlit Community Cloud, `packages.txt` installs Tesseract/Poppler system packages.

## Setup

```bash
python -m venv .venv

# Windows
.\.venv\Scripts\activate

# macOS / Linux
source .venv/bin/activate

pip install -r requirements-dev.txt
copy .env.example .env   # or: cp .env.example .env
```

Edit `.env` (never commit it):

- `SUPABASE_URL` — `https://<project-ref>.supabase.co`
- `SUPABASE_ANON_KEY` or `SUPABASE_PUBLISHABLE_KEY` — **never** the service role key
- Optional: `TESSERACT_CMD`, `POPPLER_PATH`, `TESSDATA_PREFIX` if tools are not on `PATH`
- Optional LLM: `EXTRACTION_MODE=llm` plus `LLM_*` (also needs DB `llm_enabled` and user consent)

In Supabase Auth, enable email sign-up / confirmation as your org requires. New accounts start as AP clerk.

## Run

```bash
.\.venv\Scripts\streamlit.exe run app.py
# or: streamlit run app.py
```

Open [http://localhost:8501](http://localhost:8501).

Optional API:

```bash
uvicorn backend.app.main:app --reload
```

## Tests

```bash
# Unit / contract tests (no live Supabase)
pytest -m "not e2e" -q

# Live e2e (only if TEST_* is set in .env)
pytest -m e2e -q
```

CI runs the non-e2e suite on every push/PR (see `.github/workflows/ci.yml`).

## Project layout

```
app.py                 # Streamlit entry
ledgerlens/            # UI, repo (supabase-py), pipeline, i18n, models
backend/               # FastAPI upload / extraction services
tests/                 # unit, golden samples, gated e2e
scripts/               # golden generation, extraction eval
.streamlit/            # theme / config
```

## Roles (high level)

| Role | Typical access |
| --- | --- |
| `ap_clerk` | Upload, queue |
| `buyer` / `approver` / `finance_manager` | Queue, vendor risk; FM also audit |
| `admin` | All of the above + exchange rates, auto-approve policy, retention |

RLS in Supabase decides what each role may read or write.

## Security notes

- Use the **anon / publishable** key only. The app rejects service-role configuration.
- Keep secrets in `.env` or Streamlit Cloud secrets — not in git.
- Business rules for match, route, and approve live in the database; the UI is a client.

## License

Proprietary / all rights reserved unless you add a license file.
