"""JWT authentication and authenticated project scope (G4)."""
from __future__ import annotations

import os

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from backend.contracts import ComponentNotConfigured, Scope

_bearer = HTTPBearer(auto_error=False)


class AuthenticatedPrincipal(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    user_id: str = Field(min_length=1, max_length=128)
    project_ids: frozenset[str]
    roles: frozenset[str] = frozenset()

    def scope_for(self, project_id: str) -> Scope:
        if project_id not in self.project_ids:
            raise HTTPException(status_code=403, detail={"code": "PROJECT_FORBIDDEN"})
        return Scope(user_id=self.user_id, project_id=project_id)


def _auth_secret() -> str:
    from dotenv import load_dotenv
    from pathlib import Path

    load_dotenv(Path(__file__).resolve().parents[1] / ".env", override=False)
    secret = os.getenv("AUTH_SECRET", "")
    if len(secret.encode("utf-8")) < 32:
        raise ComponentNotConfigured("AUTH_SECRET")
    return secret


def current_principal(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> AuthenticatedPrincipal:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(status_code=401, detail={"code": "AUTHENTICATION_REQUIRED"})
    try:
        import jwt
    except ImportError as exc:
        raise ComponentNotConfigured("JWT_VALIDATION") from exc

    try:
        claims = jwt.decode(
            credentials.credentials,
            _auth_secret(),
            algorithms=["HS256"],
            options={"require": ["exp", "sub"]},
        )
        user_id = claims.get("sub")
        project_ids = claims.get("project_ids")
        roles = claims.get("roles", [])
        if (not isinstance(user_id, str) or not isinstance(project_ids, list)
                or not project_ids or any(not isinstance(item, str) or not item for item in project_ids)
                or not isinstance(roles, list)
                or any(not isinstance(role, str) for role in roles)):
            raise ValueError("JWT_CLAIMS_INVALID")
        return AuthenticatedPrincipal(
            user_id=user_id,
            project_ids=frozenset(project_ids),
            roles=frozenset(roles),
        )
    except ComponentNotConfigured:
        raise
    except (ImportError, jwt.InvalidTokenError, TypeError, ValueError, ValidationError) as exc:
        raise HTTPException(status_code=401, detail={"code": "JWT_INVALID"}) from exc


def current_user_id(
    principal: AuthenticatedPrincipal = Depends(current_principal),
) -> str:
    return principal.user_id
