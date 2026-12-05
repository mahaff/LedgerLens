"""Guards the project rules: no float money, no service_role, no SQL/migrations in Python."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCES = [ROOT / "app.py", *(ROOT / "ledgerlens").rglob("*.py"), *(ROOT / "backend").rglob("*.py")]
# money.py: documented float boundary. ocr.py: Tesseract word confidence (not money).
# matching.py: rapidfuzz similarity scores 0-100 (not money).
FLOAT_ALLOWED = {"money.py", "ocr.py", "matching.py"}


def _code(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_no_float_conversions_of_money():
    for path in SOURCES:
        text = _code(path)
        if path.name in FLOAT_ALLOWED:
            continue
        assert not re.search(r"\bfloat\(", text), path
        assert "Decimal(float" not in text, path


def test_service_role_is_never_referenced():
    for path in SOURCES:
        assert "service_role" not in _code(path).lower(), path


def test_no_raw_sql_or_ddl_in_python():
    forbidden = re.compile(r"\b(create\s+table|alter\s+table|create\s+function|drop\s+table)\b", re.I)
    for path in SOURCES:
        assert not forbidden.search(_code(path)), path


def test_python_never_writes_approved_status():
    """Only route_invoice / approve_invoice in the DB may set status approved."""
    write_approved = re.compile(
        r"""(?:["']status["']\s*:\s*["']approved["']|\.update\(\s*\{[^}]*["']status["']\s*:\s*["']approved["'])"""
    )
    for path in SOURCES:
        assert not write_approved.search(_code(path)), path
