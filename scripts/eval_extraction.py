"""Run rules (+ optional llm) extraction on each golden invoice; print accuracy tables.

Usage:  python scripts/eval_extraction.py
Uses EXTRACTION_MODE / LLM_* from the environment (.env names in .env.example only).
"""

from __future__ import annotations

import json
import os
import sys
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.app.schemas import InvoiceExtraction  # noqa: E402
from backend.app.services.extraction import extract_invoice  # noqa: E402
from backend.app.services.ocr import run_ocr  # noqa: E402
from ledgerlens.config import load_config  # noqa: E402

GOLDEN = Path(os.environ.get("TEST_GOLDEN_DIR") or ROOT / "tests" / "golden")
FIELDS = (
    "invoice_number",
    "issue_date",
    "vendor_vat",
    "po_number",
    "subtotal",
    "vat_amount",
    "total",
    "iban",
)


def _norm(value) -> str:
    if value is None:
        return ""
    if hasattr(value, "isoformat"):
        return value.isoformat()
    if isinstance(value, Decimal):
        return format(value, "f")
    text = str(value).strip()
    if text.replace(".", "", 1).isdigit() and "." in text:
        return format(Decimal(text), "f")
    return text.replace(" ", "").upper() if text[:2].upper() == "SA" else text


def _get(ex: InvoiceExtraction, name: str):
    return getattr(ex, name)


def _score(expected: dict, ex: InvoiceExtraction) -> tuple[dict[str, bool], list[tuple[str, str, str]]]:
    hits: dict[str, bool] = {}
    diffs: list[tuple[str, str, str]] = []
    for name in FIELDS:
        want = _norm(expected["fields"].get(name))
        got = _norm(_get(ex, name))
        # Dates: accept YYYY-MM-DD vs other parsed forms already normalized by extractor
        ok = want == got or (name == "issue_date" and want and got and want[:10] == got[:10])
        hits[name] = ok
        if not ok:
            diffs.append((name, want or "∅", got or "∅"))
    # line count + first sku
    want_lines = expected["fields"].get("lines") or []
    got_lines = ex.lines or []
    line_ok = len(want_lines) == len(got_lines)
    if want_lines and got_lines:
        line_ok = line_ok and _norm(want_lines[0].get("sku")) == _norm(got_lines[0].sku)
    hits["lines"] = line_ok
    if not line_ok:
        diffs.append(
            (
                "lines",
                f"n={len(want_lines)} sku={(want_lines[0].get('sku') if want_lines else '')}",
                f"n={len(got_lines)} sku={(got_lines[0].sku if got_lines else '')}",
            )
        )
    return hits, diffs


def _table(rows: list[list[str]]) -> str:
    widths = [max(len(r[i]) for r in rows) for i in range(len(rows[0]))]
    out = []
    for i, row in enumerate(rows):
        out.append(" | ".join(cell.ljust(widths[j]) for j, cell in enumerate(row)))
        if i == 0:
            out.append("-+-".join("-" * w for w in widths))
    return "\n".join(out)


def _run_mode(mode: str, allow_llm: bool) -> None:
    cfg = load_config()
    scenarios = sorted(p for p in GOLDEN.iterdir() if p.is_dir() and (p / "expected.json").is_file())
    field_hits = {f: [0, 0] for f in (*FIELDS, "lines")}
    all_diffs: list[tuple[str, str, str, str]] = []
    print(f"\n=== mode={mode} allow_llm={allow_llm} ===")
    for folder in scenarios:
        expected = json.loads((folder / "expected.json").read_text(encoding="utf-8"))
        path = folder / expected["file"]
        try:
            ocr = run_ocr(path.read_bytes())
            ex = extract_invoice(ocr, mode=mode, cfg=cfg, allow_llm=allow_llm)
            hits, diffs = _score(expected, ex)
            ok = all(hits.values())
            print(f"{'PASS' if ok else 'FAIL'}  {folder.name}  (ocr_pages={ocr.pages}, mode={ex.mode}, fell_back={ex.fell_back})")
            for k, good in hits.items():
                field_hits[k][1] += 1
                field_hits[k][0] += int(good)
            for name, want, got in diffs:
                all_diffs.append((folder.name, name, want, got))
        except Exception as exc:
            print(f"FAIL  {folder.name}  ({type(exc).__name__}: {exc})")
            for k in field_hits:
                field_hits[k][1] += 1

    rows = [["field", "correct", "total", "accuracy"]]
    for name, (c, t) in field_hits.items():
        pct = f"{(100.0 * c / t):.1f}%" if t else "-"
        rows.append([name, str(c), str(t), pct])
    print("\nPer-field accuracy")
    print(_table(rows))
    print("\nDiffering fields")
    if not all_diffs:
        print("(none)")
    else:
        print(_table([["scenario", "field", "expected", "got"], *[[a, b, c, d] for a, b, c, d in all_diffs]]))


def main() -> None:
    if not GOLDEN.is_dir():
        raise SystemExit(f"Missing {GOLDEN}; run scripts/generate_golden.py first")
    _run_mode("rules", allow_llm=False)
    cfg = load_config()
    if cfg.llm_configured:
        _run_mode("llm", allow_llm=True)
    else:
        print("\nSKIP  llm mode (LLM_API_KEY / LLM_MODEL not configured)")


if __name__ == "__main__":
    main()
