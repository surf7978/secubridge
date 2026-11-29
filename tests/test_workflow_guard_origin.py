"""WorkflowGuard 출처 검사: 프록시 뒤(Vercel → Cloud Run)에서 공개 화면 출처를 허용하는지."""
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.workflow.api import WorkflowGuard

PUBLIC = "https://secubridge-frontend.vercel.app"
BACKEND = "http://proj3-d-example-du.a.run.app"  # Cloud Run 뒤 uvicorn이 보는 base_url


def client():
    app = FastAPI()

    @app.post("/api/workflow/projects", status_code=201)
    def create():
        return {"ok": True}

    app.add_middleware(WorkflowGuard)
    return TestClient(app, base_url=BACKEND)


def post(origin):
    headers = {"Origin": origin} if origin else {}
    return client().post("/api/workflow/projects", json={}, headers=headers)


def test_public_password_origin_is_allowed_behind_proxy(monkeypatch):
    monkeypatch.setenv("PASSWORD_AUTH_ORIGIN", PUBLIC)
    assert post(PUBLIC).status_code == 201


def test_other_origin_is_still_rejected(monkeypatch):
    monkeypatch.setenv("PASSWORD_AUTH_ORIGIN", PUBLIC)
    response = post("https://evil.example")
    assert response.status_code == 403 and response.json() == {"code": "ORIGIN_REJECTED"}


def test_public_origin_rejected_when_password_auth_not_configured(monkeypatch):
    monkeypatch.delenv("PASSWORD_AUTH_ORIGIN", raising=False)
    assert post(PUBLIC).status_code == 403


def test_backend_own_origin_still_allowed(monkeypatch):
    monkeypatch.delenv("PASSWORD_AUTH_ORIGIN", raising=False)
    assert post(BACKEND).status_code == 201
    assert post(None).status_code == 201


def test_every_listed_password_origin_is_allowed(monkeypatch):
    other = "https://proj3-d-npjhzxlslq-du.a.run.app"
    monkeypatch.setenv("PASSWORD_AUTH_ORIGIN", f"{PUBLIC}, {other}/")
    assert post(PUBLIC).status_code == 201
    assert post(other).status_code == 201
    assert post("https://evil.example").status_code == 403
