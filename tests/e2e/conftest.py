"""Live Supabase fixtures for e2e tests. Skipped unless TEST_SUPABASE_URL is set."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from ledgerlens.auth import new_client, sign_in
from ledgerlens.config import AppConfig
from ledgerlens.models import Profile, Role
from ledgerlens.repo import Repo

ROOT = Path(__file__).resolve().parents[2]
GOLDEN = Path(os.environ.get("TEST_GOLDEN_DIR") or ROOT / "tests" / "golden")

ROLE_EMAIL_VARS = {
    Role.ap_clerk: "TEST_EMAIL_AP_CLERK",
    Role.buyer: "TEST_EMAIL_BUYER",
    Role.warehouse: "TEST_EMAIL_WAREHOUSE",
    Role.approver: "TEST_EMAIL_APPROVER",
    Role.finance_manager: "TEST_EMAIL_FINANCE_MANAGER",
    Role.admin: "TEST_EMAIL_ADMIN",
}


def _env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    if value is None or not str(value).strip():
        return default
    return value.strip()


@pytest.fixture(scope="session")
def e2e_enabled() -> bool:
    return bool(_env("TEST_SUPABASE_URL"))


@pytest.fixture(scope="session")
def e2e_cfg(e2e_enabled) -> AppConfig:
    if not e2e_enabled:
        pytest.skip("TEST_SUPABASE_URL not set")
    url = _env("TEST_SUPABASE_URL")
    key = _env("TEST_SUPABASE_ANON_KEY") or _env("SUPABASE_ANON_KEY") or _env("SUPABASE_PUBLISHABLE_KEY")
    if not key:
        pytest.skip("TEST_SUPABASE_ANON_KEY not set")
    return AppConfig(
        supabase_url=url,
        supabase_anon_key=key,
        storage_bucket=_env("TEST_STORAGE_BUCKET") or _env("STORAGE_BUCKET") or "invoices",
    )


@pytest.fixture(scope="session")
def e2e_password(e2e_enabled) -> str:
    if not e2e_enabled:
        pytest.skip("TEST_SUPABASE_URL not set")
    password = _env("TEST_PASSWORD")
    if not password:
        pytest.skip("TEST_PASSWORD not set")
    return password


@pytest.fixture(scope="session")
def golden_dir() -> Path:
    if not GOLDEN.is_dir() or not any(GOLDEN.glob("*/expected.json")):
        pytest.skip("tests/golden missing; run scripts/generate_golden.py")
    return GOLDEN


@pytest.fixture
def as_role(e2e_cfg: AppConfig, e2e_password: str):
    def _factory(role: Role) -> tuple[object, Repo, Profile]:
        var = ROLE_EMAIL_VARS[role]
        email = _env(var)
        if not email:
            pytest.skip(f"{var} not set")
        client = new_client(e2e_cfg)
        profile = sign_in(client, email, e2e_password)
        assert profile.role == role, f"expected {role}, got {profile.role} for {email}"
        return client, Repo(client), profile

    return _factory


@pytest.fixture
def clerk(as_role):
    return as_role(Role.ap_clerk)
