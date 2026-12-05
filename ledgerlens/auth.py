"""Per-session Supabase client. Anon key + the signed-in user's JWT only."""

from typing import Any

from supabase import Client, SupabaseException, create_client

from .config import AppConfig
from .models import Profile
from .repo import Repo


def describe_url(url: str) -> str:
    """Safe one-line shape of SUPABASE_URL for error messages (no secrets)."""
    text = (url or "").strip()
    return (
        f"len={len(text)} starts_https={text.lower().startswith('https://')} "
        f"has_supabase_co={'.supabase.co' in text.lower()} "
        f"prefix={text[:20]!r}"
    )


def new_client(cfg: AppConfig) -> Client:
    # One client per browser session: it carries that user's JWT, so never share/cache globally.
    try:
        return create_client(cfg.supabase_url, cfg.supabase_anon_key)
    except SupabaseException as exc:
        if "Invalid URL" in str(exc):
            raise SupabaseException(
                f"Invalid URL — check SUPABASE_URL in .env "
                f"({describe_url(cfg.supabase_url)}). "
                f"Expected https://<project-ref>.supabase.co"
            ) from exc
        raise


def _profile_or_explain(client: Client, user_id: str) -> Profile:
    try:
        return Repo(client).me(user_id)
    except Exception as exc:
        raise RuntimeError(
            "Signed in, but no profiles row for this user. "
            "Confirm the handle_new_user trigger ran, or insert a profiles row."
        ) from exc


def sign_in(client: Client, email: str, password: str) -> Profile:
    res = client.auth.sign_in_with_password({"email": email.strip(), "password": password})
    if res.user is None:
        raise ValueError("sign_in_failed")
    return _profile_or_explain(client, res.user.id)


class EmailConfirmationRequired(RuntimeError):
    """Supabase still has Confirm email enabled (or this user was created while it was)."""


def project_ref(client: Client) -> str:
    raw = str(getattr(client, "supabase_url", "") or "")
    # https://<ref>.supabase.co/
    host = raw.rstrip("/").split("//")[-1]
    return host.split(".")[0] if host else ""


def providers_url(client: Client) -> str | None:
    ref = project_ref(client)
    return f"https://supabase.com/dashboard/project/{ref}/auth/providers" if ref else None


def sign_up(client: Client, email: str, password: str, full_name: str = "") -> Profile:
    """Create an Auth user and return a Profile. Fails clearly if Confirm email is still on."""
    email = email.strip()
    if len(password) < 6:
        raise ValueError("password_too_short")
    res = client.auth.sign_up(
        {
            "email": email,
            "password": password,
            "options": {"data": {"full_name": full_name.strip() or email}},
        }
    )
    if res.user is None:
        raise ValueError("sign_up_failed")
    if res.session is not None:
        return _profile_or_explain(client, res.user.id)

    # No session ⇒ Confirm email is still enabled. Try sign-in so we surface the Auth error.
    try:
        return sign_in(client, email, password)
    except Exception as exc:
        link = providers_url(client) or "Authentication → Sign In / Providers → Email"
        raise EmailConfirmationRequired(
            "Supabase Confirm email is still ON, so new accounts get no session. "
            f"Open {link} → Email → turn OFF “Confirm email” → Save. "
            "Then delete this unconfirmed user under Authentication → Users and create the account again."
        ) from exc


def sign_out(client: Any) -> None:
    try:
        client.auth.sign_out()
    except Exception:
        pass
