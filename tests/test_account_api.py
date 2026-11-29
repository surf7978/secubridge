import time
import jwt
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from backend.account import router, account_pool
from backend.auth import current_principal
from backend.api_errors import install_api_error_handlers
from fastapi.security import HTTPAuthorizationCredentials

SECRET = "account-test-only-secret-value-32-bytes-long"

def token(subject="a", **changes):
    claims = dict(sub=subject, iss="secubridge-account-worker", aud="secubridge-account",
                  iat=int(time.time()), exp=int(time.time()) + 30)
    claims.update(changes)
    return jwt.encode(claims, SECRET, algorithm="HS256")

@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("AUTH_SECRET", SECRET)
    app = FastAPI()
    app.include_router(router)
    install_api_error_handlers(app)
    def forbidden_db():
        pytest.fail("Invalid request reached database")
    app.dependency_overrides[account_pool] = forbidden_db
    return TestClient(app)

@pytest.mark.parametrize("authorization", [None, "Bearer bad", "Bearer " + token(exp=1),
    "Bearer " + token(aud="other"), "Bearer " + token(iss="other"),
    "Bearer " + token(exp=int(time.time()) + 300)])
def test_invalid_auth_never_reaches_db(client, authorization):
    response = client.get(
        "/v1/account/profile",
        headers={"Authorization": authorization} if authorization else {},
    )
    assert response.status_code == 401
    assert response.json() == {
        "code": "AUTHENTICATION_REQUIRED" if authorization is None
        else "ACCOUNT_TOKEN_INVALID"
    }

def test_account_token_cannot_authorize_workflow(monkeypatch):
    monkeypatch.setenv("AUTH_SECRET", SECRET)
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as error:
        current_principal(HTTPAuthorizationCredentials(scheme="Bearer", credentials=token()))
    assert error.value.status_code == 401

def test_missing_database_fails_closed(monkeypatch):
    monkeypatch.setenv("AUTH_SECRET", SECRET)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    app = FastAPI()
    app.include_router(router)
    install_api_error_handlers(app)
    response = TestClient(app).get(
        "/v1/account/profile", headers={"Authorization": "Bearer " + token()})
    assert response.status_code == 503
    assert response.json() == {"code": "ACCOUNT_STORAGE_UNAVAILABLE"}
