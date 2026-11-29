from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import BaseModel

from backend.account import router as account_router
from backend.api_errors import install_api_error_handlers
from backend.workflow.api import install as install_workflow
from backend.workflow.store import WorkflowError


class RequestBody(BaseModel):
    name: str


def make_client():
    app = FastAPI()
    install_workflow(app)
    app.include_router(account_router)
    install_api_error_handlers(app)

    @app.get("/test/http-error")
    def http_error():
        raise HTTPException(status_code=401, detail="sensitive token detail")

    @app.get("/test/code-error")
    def code_error():
        raise HTTPException(
            status_code=409,
            detail={"code": "DRAFT_CONFLICT", "private": "must not be returned"},
        )

    @app.get("/test/workflow-error")
    def workflow_error():
        raise WorkflowError(422, "PROJECT_CONDITIONS_REQUIRED", {"questions": ["Java version"]})

    @app.post("/test/validation")
    def validation(body: RequestBody):
        return body

    @app.get("/test/unhandled")
    def unhandled():
        raise RuntimeError("private request data")

    return TestClient(app, raise_server_exceptions=False), app


def test_http_exceptions_return_only_a_top_level_code():
    client, _ = make_client()

    fallback = client.get("/test/http-error")
    assert fallback.status_code == 401
    assert fallback.json() == {"code": "AUTHENTICATION_REQUIRED"}

    explicit = client.get("/test/code-error")
    assert explicit.status_code == 409
    assert explicit.json() == {"code": "DRAFT_CONFLICT"}

    missing = client.get("/route-that-does-not-exist")
    assert missing.status_code == 404
    assert missing.json() == {"code": "NOT_FOUND"}


def test_workflow_error_fields_remain_top_level():
    client, _ = make_client()
    response = client.get("/test/workflow-error")

    assert response.status_code == 422
    assert response.json() == {
        "code": "PROJECT_CONDITIONS_REQUIRED",
        "questions": ["Java version"],
    }


def test_validation_and_unhandled_errors_use_fixed_codes():
    client, _ = make_client()

    invalid = client.post("/test/validation", json={"unexpected": "field"})
    assert invalid.status_code == 422
    assert invalid.json() == {"code": "INVALID_REQUEST"}

    failed = client.get("/test/unhandled")
    assert failed.status_code == 500
    assert failed.json() == {"code": "INTERNAL_SERVER_ERROR"}
    assert "private request data" not in failed.text


def test_account_and_workflow_openapi_share_error_schema():
    _, app = make_client()
    schema = app.openapi()
    error_schema = schema["components"]["schemas"]["ErrorResponse"]

    assert error_schema["required"] == ["code"]
    assert set(error_schema["properties"]) == {"code", "questions"}
    for path, method, status in (
        ("/v1/account/profile", "get", "401"),
        ("/api/workflow/projects", "get", "401"),
    ):
        response_schema = schema["paths"][path][method]["responses"][status][
            "content"]["application/json"]["schema"]
        assert response_schema == {"$ref": "#/components/schemas/ErrorResponse"}


def test_memory_and_remediation_routes_document_shared_error_schema():
    from backend.main import app

    schema = app.openapi()
    for path, method in (
        ("/v1/memories", "put"),
        ("/v1/remediation/answer", "post"),
        ("/v1/remediation/answer/{execution_id}/approval", "post"),
    ):
        response_schema = schema["paths"][path][method]["responses"]["503"][
            "content"]["application/json"]["schema"]
        assert response_schema == {"$ref": "#/components/schemas/ErrorResponse"}
