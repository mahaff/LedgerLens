"""Locate Tesseract, its language data and Poppler (explicit env > PATH > known locations)."""

import os
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
LOCAL_TOOLS = ROOT / ".tools"

_WINDOWS_TESSERACT = (
    Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe"),
    Path(r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe"),
)


def find_tesseract(explicit: str | None = None) -> str | None:
    if explicit and Path(explicit).exists():
        return explicit
    if found := shutil.which("tesseract"):
        return found
    for candidate in (*_WINDOWS_TESSERACT, *LOCAL_TOOLS.glob("Tesseract-OCR/tesseract.exe")):
        if candidate.exists():
            return str(candidate)
    return None


def ensure_tessdata() -> None:
    """Honour TESSDATA_PREFIX; otherwise use the project-local .tools/tessdata if present."""
    if os.environ.get("TESSDATA_PREFIX"):
        return
    local = LOCAL_TOOLS / "tessdata"
    if local.is_dir():
        os.environ["TESSDATA_PREFIX"] = str(local)


def find_poppler(explicit: str | None = None) -> str | None:
    """Directory holding pdftoppm, or None to let pdf2image use PATH."""
    if explicit and Path(explicit).is_dir():
        return explicit
    if shutil.which("pdftoppm"):
        return None
    for exe in LOCAL_TOOLS.glob("poppler/**/pdftoppm.exe"):
        return str(exe.parent)
    return None
