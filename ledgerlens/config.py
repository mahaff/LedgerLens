"""Configuration from environment variables (or Streamlit secrets when hosted).

Only variable *names* are documented in .env.example; values never live in code.
"""

import os
import re
from typing import Literal

from pydantic import BaseModel

from pathlib import Path

_ENV_FILE = Path(__file__).resolve().parent.parent / ".env"

try:
    from dotenv import load_dotenv as _load_dotenv
except ImportError:  # pragma: no cover
    _load_dotenv = None  # type: ignore[assignment]


def _load_env() -> None:
    """Reload project .env on every config read so Streamlit reruns pick up edits."""
    if _load_dotenv is not None:
        _load_dotenv(_ENV_FILE, override=True)


_load_env()

DEFAULT_LLM_BASE_URL = "https://api.x.ai/v1"  # xAI Grok (OpenAI-compatible)
_URL_OK = re.compile(r"^https://[a-z0-9-]+\.supabase\.co/?$", re.I)


class ConfigError(RuntimeError):
    def __init__(self, missing: list[str]) -> None:
        super().__init__(", ".join(missing))
        self.missing = missing


class AppConfig(BaseModel):
    supabase_url: str
    supabase_anon_key: str
    storage_bucket: str = "invoices"
    ocr_langs: str = "eng+ara"
    tesseract_cmd: str | None = None
    poppler_path: str | None = None
    default_lang: Literal["en", "ar"] = "en"
    extraction_mode: Literal["rules", "llm"] = "rules"
    llm_base_url: str = DEFAULT_LLM_BASE_URL
    llm_api_key: str | None = None
    llm_model: str | None = None

    @property
    def llm_configured(self) -> bool:
        return bool(self.llm_base_url and self.llm_api_key and self.llm_model)


def _clean(value: str | None) -> str | None:
    """Strip whitespace and a single layer of wrapping quotes from dotenv values."""
    if value is None:
        return None
    text = value.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        text = text[1:-1].strip()
    return text or None


def _read(name: str) -> str | None:
    value = _clean(os.environ.get(name))
    if value:
        return value
    try:
        import streamlit as st

        secret = st.secrets.get(name)
    except Exception:
        return None
    return _clean(str(secret) if secret else None)


def _anon_key() -> str | None:
    """Prefer SUPABASE_ANON_KEY; accept Supabase's newer publishable key name. Never the secret key."""
    return _read("SUPABASE_ANON_KEY") or _read("SUPABASE_PUBLISHABLE_KEY")


def load_config() -> AppConfig:
    _load_env()
    url = _read("SUPABASE_URL") or ""
    key = _anon_key() or ""
    missing: list[str] = []
    if not url:
        missing.append("SUPABASE_URL")
    elif not _URL_OK.match(url.rstrip("/")):
        missing.append("SUPABASE_URL (must be https://<project-ref>.supabase.co)")
    if not key:
        missing.append("SUPABASE_ANON_KEY (or SUPABASE_PUBLISHABLE_KEY)")
    if missing:
        raise ConfigError(missing)
    lang = _read("DEFAULT_LANG") or "en"
    mode = (_read("EXTRACTION_MODE") or "rules").strip().lower()
    return AppConfig(
        supabase_url=url.rstrip("/"),
        supabase_anon_key=key,
        storage_bucket=_read("STORAGE_BUCKET") or "invoices",
        ocr_langs=_read("OCR_LANGS") or "eng+ara",
        tesseract_cmd=_read("TESSERACT_CMD"),
        poppler_path=_read("POPPLER_PATH"),
        default_lang="ar" if lang == "ar" else "en",
        extraction_mode="llm" if mode == "llm" else "rules",
        llm_base_url=_read("LLM_BASE_URL") or DEFAULT_LLM_BASE_URL,
        llm_api_key=_read("LLM_API_KEY"),
        llm_model=_read("LLM_MODEL"),
    )
