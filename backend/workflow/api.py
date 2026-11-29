"""Identity is supplied by the host application, never by a client user header."""
import inspect as python_inspect
import os
from pathlib import Path
import sqlite3
from typing import Literal
from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import FileResponse, Response
from pydantic import ValidationError
from backend.api_errors import API_ERROR_RESPONSES
from backend.contracts import MemoryItem, MemoryWriteRequest
from .engine import Engine
from .models import ProjectCreate, ActionRequest
from .sources import pdf_path
from .store import Store, WorkflowError

router = APIRouter(
    prefix="/api/workflow",
    tags=["submission-workflow"],
    responses=API_ERROR_RESPONSES,
)


async def identity(request: Request):
    provider = getattr(request.app.state, "workflow_identity_provider", None)
    if provider is not None:
        actor = provider(request)
        if python_inspect.isawaitable(actor):
            actor = await actor
        if not actor:
            raise WorkflowError(401, "AUTHENTICATION_REQUIRED")
    elif os.getenv("WORKFLOW_LOCAL_AUTH") == "1" and os.getenv("WORKFLOW_DEV_USER"):
        # Explicit local-only development switch; proxy-facing requests cannot use it.
        if request.client.host not in ("127.0.0.1", "::1", "testclient") or request.url.hostname not in ("127.0.0.1", "localhost", "::1", "testserver") or any(h in request.headers for h in ("forwarded", "x-forwarded-for", "x-forwarded-host")):
            raise WorkflowError(403, "LOCAL_AUTH_LOOPBACK_ONLY")
        actor = os.environ["WORKFLOW_DEV_USER"]
    else:
        raise WorkflowError(503, "AUTH_BRIDGE_NOT_CONFIGURED")
    if not isinstance(actor, str) or not 1 <= len(actor) <= 128:
        raise WorkflowError(503, "INVALID_AUTH_CONTEXT")
    return actor


def engine(request: Request):
    configured = getattr(request.app.state, "workflow_engine", None)
    if configured is not None:
        return configured
    if os.getenv("WORKFLOW_STORE") == "postgres":
        from .postgres_store import PostgresStore
        from backend.services.gcp_iam_membership import ProjectIamMembership
        project = os.getenv('GCP_TEAM_PROJECT_ID', '').strip()
        try:
            membership = ProjectIamMembership(project) if project else None
        except ValueError:
            raise WorkflowError(503, 'GCP_MEMBERSHIP_UNAVAILABLE') from None
        configured = Engine(PostgresStore(os.getenv("DATABASE_URL", "").strip(), membership), require_langgraph=True)
        request.app.state.workflow_engine = configured
        return configured
    if os.getenv("WORKFLOW_BRIDGE_SECRET"):
        # Never let an enabled external identity bridge write to ephemeral SQLite.
        raise WorkflowError(503, "WORKFLOW_STORE_UNAVAILABLE")
    # Deliberately does not read DATABASE_URL or connect to the operational database.
    path = Path(__file__).resolve().parents[2] / "output/workflow/workflow.sqlite3"
    configured = Engine(Store(path))
    request.app.state.workflow_engine = configured
    return configured


@router.get("/projects")
def projects(actor=Depends(identity), service=Depends(engine)):
    return service.store.list(actor)


@router.post("/projects", status_code=201)
def create(body: ProjectCreate, actor=Depends(identity), service=Depends(engine)):
    result = service.store.create(actor, body)
    return service.view(result["id"], actor)


@router.get("/projects/{project_id}")
def detail(project_id: str, actor=Depends(identity), service=Depends(engine)):
    return service.view(project_id, actor)


@router.post("/projects/{project_id}/actions/{action}")
def execute(project_id: str, action: str, body: ActionRequest, request: Request, actor=Depends(identity), service=Depends(engine)):
    try:
        if service.require_langgraph and action in ('generate', 'approve', 'reject'):
            from .graph_bridge import execute as execute_graph
            return execute_graph(request, service, project_id, actor, action, body)
        return service.execute(project_id, actor, action, body)
    except ValidationError:
        raise WorkflowError(422, "INVALID_ACTION_FIELDS") from None


@router.get("/projects/{project_id}/actions/generate/progress")
def generate_progress(project_id: str, request: Request, request_id: str = Query(pattern=r"^[A-Za-z0-9_-]{8,100}$"),
                      actor=Depends(identity), service=Depends(engine)):
    # 생성 요청과 같은 request_id의 진행 단계만 읽는다. 다른 사용자·없는 요청은 같은 queued 응답이다.
    from .generate_progress import progress
    return progress(request, service, project_id, actor, request_id)


@router.get("/projects/{project_id}/artifacts/{artifact_id}")
def artifact(project_id: str, artifact_id: str, actor=Depends(identity), service=Depends(engine)):
    item = service.store.artifact(project_id, artifact_id, actor)
    # Never reflect untrusted filenames in response headers; attachment + nosniff.
    project = service.store.read(project_id, actor)
    suffix = ".md" if any(r["id"] == artifact_id for r in project["state"].get("reports", [])) else ".bin"
    return Response(bytes(item["content"]), media_type="application/octet-stream", headers={
        "Content-Disposition": f'attachment; filename="artifact-{artifact_id}{suffix}"',
        "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"})


@router.get("/projects/{project_id}/sources/{citation_id}")
def source(project_id: str, citation_id: str, actor=Depends(identity), service=Depends(engine)):
    project = service.store.read(project_id, actor)
    for item in (project["state"]["retrieval"] or {}).get("sources", []):
        if item["id"] == citation_id:
            return item
    raise WorkflowError(404, "SOURCE_NOT_FOUND")


def _memory_store(request: Request):
    store = getattr(request.app.state, "memory_store", None)
    if store is None:
        raise WorkflowError(503, "MEMORY_STORE_UNAVAILABLE")
    return store


def _memory_call(call):
    from backend.memory import InvalidMemoryValue, MemoryLimitExceeded, MemoryStoreUnavailable
    try:
        return call()
    except (InvalidMemoryValue, MemoryLimitExceeded) as exc:
        raise WorkflowError(422, str(exc)) from None
    except MemoryStoreUnavailable as exc:
        from backend.db_errors import log_db_error
        log_db_error("MEMORY_STORE_UNAVAILABLE", exc)
        raise WorkflowError(503, "MEMORY_STORE_UNAVAILABLE") from None


# 화면(비밀번호 세션) 사용자가 /v1/memories와 같은 표·같은 검증으로 기억을 관리한다.
# user_id는 세션 actor에서만 얻는다. 업무 프로젝트의 사실(언어·프레임워크·기준 문서)은
# 프로젝트 환경 정보가 원본이고 초안 입력에 매번 들어가므로, 이 경로는 계정 범위
# answer_preference만 다룬다. project_context는 환경 정보와 어긋날 수 있어 받지 않는다.
def _account_scoped(kind):
    if kind != "answer_preference":
        raise WorkflowError(422, "PROJECT_CONTEXT_USES_ENVIRONMENT")


@router.get("/memories")
def list_memories(request: Request, actor=Depends(identity)):
    store = _memory_store(request)
    rows = _memory_call(lambda: store.list_for(user_id=actor, project_id=None))
    return {"items": [MemoryItem(**row).model_dump(mode="json") for row in rows]}


@router.post("/memories")
def save_memory(payload: MemoryWriteRequest, request: Request, actor=Depends(identity)):
    _account_scoped(payload.kind)
    store = _memory_store(request)
    row = _memory_call(lambda: store.save(user_id=actor, project_id="*",
                                          kind=payload.kind, key=payload.key, value=payload.value))
    return MemoryItem(**row).model_dump(mode="json")


@router.delete("/memories/{kind}/{key}", status_code=204)
def delete_memory(kind: Literal["project_context", "answer_preference"], key: str, request: Request,
                  actor=Depends(identity)):
    _account_scoped(kind)
    if not key or len(key) > 128:
        raise WorkflowError(422, "MEMORY_KEY_INVALID")
    store = _memory_store(request)
    if not _memory_call(lambda: store.delete(user_id=actor, project_id="*", kind=kind, key=key)):
        raise WorkflowError(404, "MEMORY_NOT_FOUND")
    return Response(status_code=204)


@router.get("/projects/{project_id}/sources/{citation_id}/pdf")
def pdf(project_id: str, citation_id: str, actor=Depends(identity), service=Depends(engine)):
    item = source(project_id, citation_id, actor, service)
    path = pdf_path(item)
    if path is None:
        raise WorkflowError(404, "PDF_NOT_CONNECTED")
    return FileResponse(path, media_type="application/pdf", filename="source.pdf", content_disposition_type="attachment",
                        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


class WorkflowGuard:
    """Bounded request body and same-origin writes, without changing other APIs."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope["path"].startswith("/api/workflow"):
            return await self.app(scope, receive, send)
        from starlette.requests import Request as StarletteRequest
        from starlette.responses import JSONResponse
        request = StarletteRequest(scope)
        if request.method in ("POST", "DELETE"):
            origin = request.headers.get("origin")
            allowed = {str(request.base_url).rstrip("/")}
            # 프록시(Vercel → Cloud Run) 뒤에서는 base_url이 공개 화면 출처와 다르다.
            # 비밀번호 세션의 check_origin과 같은 공개 출처를 허용한다.
            # 쉼표로 여러 공개 출처(예: Cloud Run 기본 주소 두 개)를 지정할 수 있다.
            allowed.update(
                part.strip().rstrip("/")
                for part in os.getenv("PASSWORD_AUTH_ORIGIN", "").split(",") if part.strip()
            )
            if origin and origin not in allowed:
                return await JSONResponse({"code": "ORIGIN_REJECTED"}, 403)(scope, receive, send)
        if request.method == "POST":
            if request.headers.get("content-type", "").split(";")[0] != "application/json":
                return await JSONResponse({"code": "JSON_REQUIRED"}, 415)(scope, receive, send)
            chunks, size = [], 0
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return
                chunk = message.get("body", b"")
                size += len(chunk)
                if size > 1600000:
                    return await JSONResponse({"code": "REQUEST_SIZE_LIMIT"}, 413)(scope, receive, send)
                chunks.append(chunk)
                if not message.get("more_body", False):
                    break
            consumed = False
            original_receive = receive
            async def replay():
                nonlocal consumed
                if not consumed:
                    consumed = True
                    return {"type": "http.request", "body": b"".join(chunks), "more_body": False}
                return await original_receive()
            receive = replay
        async def private_send(message):
            if message["type"] == "http.response.start":
                message.setdefault("headers", []).append((b"cache-control", b"no-store"))
            await send(message)
        await self.app(scope, receive, private_send)


def install(app):
    from fastapi.exceptions import RequestValidationError
    from fastapi.exception_handlers import request_validation_exception_handler
    from fastapi.responses import JSONResponse
    app.include_router(router)
    from .google_link import router as google_link_router
    app.include_router(google_link_router)
    app.add_middleware(WorkflowGuard)

    @app.exception_handler(WorkflowError)
    async def workflow_error(request, exc):
        return JSONResponse({"code": exc.code, **exc.details}, exc.status)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        if request.url.path.startswith("/api/workflow"):
            return JSONResponse({"code": "INVALID_REQUEST"}, 422)
        return await request_validation_exception_handler(request, exc)

    @app.exception_handler(sqlite3.OperationalError)
    async def store_error(request, exc):
        return JSONResponse({"code": "WORKFLOW_STORE_UNAVAILABLE"}, 503)
