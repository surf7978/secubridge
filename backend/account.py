"""Account-only authentication and PostgreSQL profile API."""
import os
import jwt
from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPBearer
from pydantic import BaseModel, ConfigDict, field_validator
from psycopg_pool import ConnectionPool
from backend.auth import _auth_secret
from backend.api_errors import API_ERROR_RESPONSES
from backend.db_errors import log_db_error

router = APIRouter(prefix="/v1/account", responses=API_ERROR_RESPONSES)
bearer = HTTPBearer(auto_error=False)

class ProfileInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    displayName: str

    @field_validator("displayName")
    @classmethod
    def valid_name(cls, value):
        value = value.strip()
        if not 1 <= len(value) <= 40 or any(ord(c) < 32 or ord(c) == 127 for c in value):
            raise ValueError("Invalid display name")
        return value

def account_subject(credentials=Depends(bearer)):
    if credentials is None:
        raise HTTPException(401, detail={"code": "AUTHENTICATION_REQUIRED"})
    try:
        claims = jwt.decode(credentials.credentials, _auth_secret(), algorithms=["HS256"],
            audience="secubridge-account", issuer="secubridge-account-worker",
            options={"require": ["sub", "exp", "iat", "iss", "aud"]})
        if not isinstance(claims["sub"], str) or not 1 <= len(claims["sub"]) <= 128:
            raise ValueError()
        if claims["exp"] - claims["iat"] > 60:
            raise ValueError()
        return claims["sub"]
    except (jwt.InvalidTokenError, ValueError, TypeError):
        raise HTTPException(401, detail={"code": "ACCOUNT_TOKEN_INVALID"}) from None

def account_pool():
    url = os.getenv("DATABASE_URL", "").strip()
    if not url:
        raise HTTPException(503, detail={"code": "ACCOUNT_STORAGE_UNAVAILABLE"})
    # Request-owned bounded pool; closed on every path, including database failure.
    try:
        with ConnectionPool(url, min_size=1, max_size=1, timeout=8,
                            kwargs={"connect_timeout": 8}) as pool:
            yield pool
    except HTTPException:
        raise
    except Exception as exc:
        log_db_error("ACCOUNT_STORAGE_UNAVAILABLE", exc)
        raise HTTPException(503, detail={"code": "ACCOUNT_STORAGE_UNAVAILABLE"}) from None

def profile(row):
    return {"userId": row[0], "displayName": row[1], "createdAt": row[2].isoformat()} if row else None

def read(connection, subject):
    return profile(connection.execute(
        "SELECT subject, display_name, created_at FROM public.sb_account_profiles "
        "WHERE issuer=%s AND subject=%s", ("chatgpt", subject)).fetchone())

@router.get("/profile")
def get_profile(subject=Depends(account_subject), pool=Depends(account_pool)):
    with pool.connection() as connection:
        return {"profile": read(connection, subject)}

@router.post("/profile")
def create_profile(body: ProfileInput, subject=Depends(account_subject), pool=Depends(account_pool)):
    with pool.connection() as connection:
        row = connection.execute(
            "INSERT INTO public.sb_account_profiles (issuer,subject,display_name) "
            "VALUES (%s,%s,%s) ON CONFLICT (issuer,subject) DO NOTHING RETURNING subject",
            ("chatgpt", subject, body.displayName)).fetchone()
        return {"profile": read(connection, subject), "created": row is not None}

@router.patch("/profile")
def update_profile(body: ProfileInput, subject=Depends(account_subject), pool=Depends(account_pool)):
    with pool.connection() as connection:
        row = connection.execute(
            "UPDATE public.sb_account_profiles SET display_name=%s "
            "WHERE issuer=%s AND subject=%s RETURNING subject",
            (body.displayName, "chatgpt", subject)).fetchone()
        if row is None:
            raise HTTPException(404, detail={"code": "PROFILE_NOT_FOUND"})
        return {"profile": read(connection, subject)}
