"""FastAPI dependencies. Every request acts as the signed-in user (anon key + user JWT)."""

from dataclasses import dataclass
from functools import lru_cache
from uuid import UUID

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from supabase import ClientOptions, create_client

from ledgerlens.config import AppConfig, ConfigError, load_config
from ledgerlens.models import Profile
from ledgerlens.repo import Repo

bearer = HTTPBearer(auto_error=False)


@dataclass
class Principal:
    repo: Repo
    profile: Profile
    cfg: AppConfig

    @property
    def user_id(self) -> UUID:
        return self.profile.id


@lru_cache(maxsize=1)
def get_config() -> AppConfig:
    try:
        return load_config()
    except ConfigError as exc:
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR, f"Missing configuration: {', '.join(exc.missing)}"
        ) from exc


def get_principal(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    cfg: AppConfig = Depends(get_config),
) -> Principal:
    if credentials is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Missing bearer token")
    token = credentials.credentials
    client = create_client(
        cfg.supabase_url,
        cfg.supabase_anon_key,
        options=ClientOptions(
            headers={"Authorization": f"Bearer {token}"},
            auto_refresh_token=False,
            persist_session=False,
        ),
    )
    try:
        user = client.auth.get_user(token).user  # validated by Supabase Auth
        if user is None:
            raise ValueError("no user")
        repo = Repo(client)
        profile = repo.me(user.id)
    except Exception as exc:  # any auth/profile failure is a 401
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token") from exc
    return Principal(repo=repo, profile=profile, cfg=cfg)
