import logging
import re

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from backend.api_errors import install_api_error_handlers
from backend.request_id import REQUEST_ID_HEADER, RequestIdMiddleware

_HEX32 = re.compile(r"^[0-9a-f]{32}$")


def make_client():
    app = FastAPI()
    install_api_error_handlers(app)
    app.add_middleware(RequestIdMiddleware)

    @app.get("/ok")
    def ok():
        return {"ok": True}

    @app.get("/http-error")
    def http_error():
        raise HTTPException(status_code=409, detail={"code": "DRAFT_CONFLICT"})

    @app.get("/unhandled")
    def unhandled():
        raise RuntimeError("private request data")

    return TestClient(app, raise_server_exceptions=False)


def test_success_and_error_responses_carry_request_id_without_changing_body():
    client = make_client()

    ok = client.get("/ok")
    conflict = client.get("/http-error")
    missing = client.get("/missing")

    assert ok.json() == {"ok": True}
    assert conflict.status_code == 409
    assert conflict.json() == {"code": "DRAFT_CONFLICT"}
    assert missing.json() == {"code": "NOT_FOUND"}
    for response in (ok, conflict, missing):
        assert _HEX32.fullmatch(response.headers[REQUEST_ID_HEADER])


def test_request_id_is_new_per_request_and_ignores_client_value():
    client = make_client()

    first = client.get("/ok", headers={REQUEST_ID_HEADER: "client-chosen"})
    second = client.get("/ok")

    assert first.headers[REQUEST_ID_HEADER] != "client-chosen"
    assert first.headers[REQUEST_ID_HEADER] != second.headers[REQUEST_ID_HEADER]


def test_unhandled_error_returns_and_logs_same_request_id(caplog):
    client = make_client()

    with caplog.at_level(logging.ERROR, logger="backend.api_errors"):
        response = client.get("/unhandled")

    request_id = response.headers[REQUEST_ID_HEADER]
    assert response.status_code == 500
    assert response.json() == {"code": "INTERNAL_SERVER_ERROR"}
    assert _HEX32.fullmatch(request_id)
    assert f"request_id={request_id}" in caplog.text
    assert "private request data" not in caplog.text


def test_main_app_attaches_request_id():
    from backend.main import app

    response = TestClient(app).get("/health")

    assert response.status_code == 200
    assert _HEX32.fullmatch(response.headers[REQUEST_ID_HEADER])
