"""FastAPI entrypoint for the authenticated remediation workflow."""
from __future__ import annotations

from contextlib import asynccontextmanager, contextmanager
from datetime import datetime, timezone
import logging
import os
from pathlib import Path
import threading
from typing import Any, Callable, Literal, Mapping
from uuid import uuid4

from dotenv import load_dotenv

# Load the real local .env before importing modules that read settings at import time.
load_dotenv(Path(__file__).resolve().parents[1] / ".env", override=False)

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response, RedirectResponse
from langgraph.types import Command

from backend.auth import AuthenticatedPrincipal, current_principal
from backend.db_errors import log_db_error
from backend.ui_assets import HTML_SECURITY_HEADERS, UiStaticFiles, ui_file
from backend.api_errors import API_ERROR_RESPONSES, install_api_error_handlers
from backend.request_id import RequestIdMiddleware
from backend.contracts import (
    ApprovalRequest,
    ClaimResponse,
    CitationResponse,
    CitationMetadata,
    ComponentNotConfigured,
    MemoryItem,
    MemoryListResponse,
    MemoryWriteRequest,
    RemediationRequest,
    RemediationResponse,
    Scope,
    public_g4_error_type,
    public_supervisor_decision,
)
from backend.graph.checkpointing import project_checkpoint_config
from backend.graph.llm_adapters import MAX_WORKFLOW_LLM_ATTEMPTS
from backend.memory import (
    InvalidMemoryValue,
    MemoryLimitExceeded,
    MemoryPrompt,
    MemoryStore,
    MemoryStoreUnavailable,
    create_memory_store,
    format_for_prompt,
)
from backend.services.langfuse_service import (
    environment_name,
    flush_observations,
    observe,
    suppress_workflow_content,
    trace_attributes,
)
from backend.services.llm import DEMO_MODE, LLMCallBudgetExceeded, LLMRunUsage, generation_config_error
from backend.services.workflow_runtime import create_workflow_runtime, execution_lock
from backend.workflow.api import install as install_workflow

logger = logging.getLogger(__name__)


def _deep_agent_enabled() -> bool:
    value = os.getenv("DEEP_AGENT_ENABLED", "false").strip().lower()
    if value in {"1", "true", "yes", "on"}:
        return True
    if value in {"0", "false", "no", "off", ""}:
        return False
    raise ComponentNotConfigured("DEEP_AGENT_ENABLED")


def _multi_agent_enabled() -> bool:
    value = os.getenv("MULTI_AGENT_ENABLED", "false").strip().lower()
    if value in {"1", "true", "yes", "on"}:
        return True
    if value in {"0", "false", "no", "off", ""}:
        return False
    raise ComponentNotConfigured("MULTI_AGENT_ENABLED")


def _orchestration_settings() -> tuple[bool, bool, str]:
    deep_agent_enabled = False if DEMO_MODE else _deep_agent_enabled()
    multi_agent_enabled = _multi_agent_enabled()
    if deep_agent_enabled and multi_agent_enabled:
        raise ComponentNotConfigured("ORCHESTRATION_MODE")
    mode = (
        "g4_multi_agent" if multi_agent_enabled
        else "deep_agent" if deep_agent_enabled
        else "single_agent"
    )
    return deep_agent_enabled, multi_agent_enabled, mode


@contextmanager
def _no_lock():
    yield True


# 시작 때 DB 연결 한도(Supabase 세션 풀 15개)에 막히면 런타임 없이 계속 떠 있던 문제(11/17 운영 503)를
# 막기 위해, 연결 실패는 백그라운드에서 간격을 늘리며 다시 시도한다. 설정 누락은 다시 시도하지 않는다.
RUNTIME_RETRY_DELAYS_SECONDS = (5, 10, 20, 40, 60)


def _open_memory_store(app: FastAPI, database_url: str) -> bool:
    """기억 저장소를 연다. 성공하면 True, 연결 문제로 실패하면 False."""
    try:
        memory_pool, memory_store = create_memory_store(
            database_url,
            Path(__file__).resolve().parents[1] / "db" / "02_user_memories.sql",
        )
    except Exception as exc:
        logger.warning(
            "memory_status=unavailable error_type=%s",
            type(exc).__name__,
        )
        log_db_error("MEMORY_STORE_UNAVAILABLE", exc)
        return False
    app.state.memory_pool = memory_pool
    app.state.memory_store = memory_store
    logger.info("memory_status=available")
    return True


def _open_workflow_runtime(app: FastAPI) -> bool:
    """업무 그래프 런타임을 연다. 성공하거나 설정 누락이면 True(다시 시도할 필요 없음)."""
    try:
        pool, graph = create_workflow_runtime()
    except ComponentNotConfigured as exc:
        app.state.workflow_error = exc.component
        return True
    except Exception as exc:
        # Keep health and scaffold status available; never expose connection details.
        app.state.workflow_error = "WORKFLOW_RUNTIME"
        logger.warning(
            "workflow_runtime_status=unavailable error_type=%s",
            type(exc).__name__,
        )
        return False
    app.state.database_pool = pool
    app.state.execution_lock = lambda key: execution_lock(pool, key)
    app.state.graph = graph
    app.state.workflow_error = None
    logger.info("workflow_runtime_status=available")
    try:
        from backend.warmup import warm_runtime

        warm_runtime()
    except Exception as exc:
        logger.warning("warmup_status=failed error_type=%s", type(exc).__name__)
    return True


def _retry_in_background(
    name: str,
    attempt: Callable[[], bool],
    stop: threading.Event,
    delays: tuple[float, ...] = RUNTIME_RETRY_DELAYS_SECONDS,
) -> threading.Thread:
    """attempt가 True를 돌려줄 때까지 delays 간격(마지막 값 반복)으로 다시 시도한다."""
    def run() -> None:
        tries = 0
        while not stop.wait(delays[min(tries, len(delays) - 1)]):
            tries += 1
            logger.info("%s_retry attempt=%d", name, tries)
            if attempt():
                return

    thread = threading.Thread(target=run, name=f"{name}-retry", daemon=True)
    thread.start()
    return thread


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.graph = None
    app.state.database_pool = None
    app.state.memory_pool = None
    app.state.memory_store = None
    app.state.workflow_error = None
    app.state.execution_lock = lambda key: _no_lock()
    stop_retry = threading.Event()
    retry_threads: list[threading.Thread] = []
    database_url = os.getenv("DATABASE_URL", "").strip()
    if database_url and not _open_memory_store(app, database_url):
        retry_threads.append(_retry_in_background(
            "memory_store", lambda: _open_memory_store(app, database_url), stop_retry,
        ))
    if DEMO_MODE:
        try:
            from langgraph.checkpoint.memory import MemorySaver
            from backend.graph.build import build_graph
            from backend.graph.llm_adapters import create_workflow_adapters

            app.state.graph = build_graph(
                checkpointer=MemorySaver(),
                approval_recorder=lambda *_args: None,
                **create_workflow_adapters(),
            )
        except Exception:
            app.state.workflow_error = "WORKFLOW_RUNTIME"
    elif not _open_workflow_runtime(app):
        retry_threads.append(_retry_in_background(
            "workflow_runtime", lambda: _open_workflow_runtime(app), stop_retry,
        ))
    try:
        yield
    finally:
        stop_retry.set()
        for thread in retry_threads:
            thread.join(timeout=10)
        pool = app.state.database_pool
        if pool is not None:
            pool.close()
        memory_pool = app.state.memory_pool
        if memory_pool is not None:
            memory_pool.close()


app = FastAPI(title="3차 프로젝트 API", lifespan=lifespan)
install_workflow(app)
install_api_error_handlers(app)
if os.getenv("WORKFLOW_BRIDGE_SECRET"):
    from backend.workflow.bridge import workflow_bridge_identity
    app.state.workflow_identity_provider = workflow_bridge_identity
from backend.account import router as account_router
app.include_router(account_router)
if os.getenv('PASSWORD_AUTH_ENABLED') == '1':
    from backend.password_admin import install as install_password_admin
    from backend.password_profile import install_profile as install_password_profile
    from backend.password_activity import install_activity
    from backend.password_auth import install as install_password_auth
    from backend.password_site import install_pages as install_password_pages
    # Register exact password routes before /api/password/{action}.
    install_password_admin(app)
    install_password_profile(app)
    install_activity(app)
    install_password_auth(app)
    install_password_pages(app)


@app.middleware("http")
async def attach_execution_id(request: Request, call_next):
    if request.method != "POST" or request.url.path != "/v1/remediation/answer":
        return await call_next(request)
    request.state.execution_id = uuid4().hex
    response = await call_next(request)
    response.headers["X-Execution-ID"] = request.state.execution_id
    trace_id = getattr(request.state, "trace_id", None)
    if isinstance(trace_id, str) and len(trace_id) == 32:
        response.headers["X-Trace-ID"] = trace_id
    return response

# 마지막에 등록해 사용자 미들웨어 중 가장 바깥에서 모든 응답에 X-Request-ID를 붙인다.
app.add_middleware(RequestIdMiddleware)

app.mount("/demo/assets", UiStaticFiles(), name="demo-assets")


@app.get("/demo", response_class=HTMLResponse, include_in_schema=False)
def demo() -> str:
    return ui_file("index.html").read_text(encoding="utf-8")


@app.get("/approval", response_class=HTMLResponse, include_in_schema=False)
def remediation_approval_page() -> HTMLResponse:
    """Browser screen for reviewing and deciding on a live remediation draft."""
    return HTMLResponse(
        ui_file("remediation-approval.html").read_text(encoding="utf-8"),
        headers=HTML_SECURITY_HEADERS,
    )


@app.get("/", include_in_schema=False)
def home() -> RedirectResponse:
    """기본 주소에서 대시보드로 이동한다."""
    return RedirectResponse("/demo", status_code=307)


@app.get("/health", responses=API_ERROR_RESPONSES)
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.exception_handler(ComponentNotConfigured)
async def not_configured(request: Request, exc: ComponentNotConfigured):
    return JSONResponse(status_code=503, content={"code": exc.code})


@app.get("/scaffold/status", responses=API_ERROR_RESPONSES)
def scaffold_status() -> dict[str, Any]:
    graph_ready = getattr(app.state, "graph", None) is not None
    model_configured = generation_config_error() is None
    auth_configured = len(os.getenv("AUTH_SECRET", "").encode("utf-8")) >= 32
    langfuse_configured = (
        os.getenv("LANGFUSE_ENABLED", "1") != "0"
        and bool(os.getenv("LANGFUSE_PUBLIC_KEY", "").strip())
        and bool(os.getenv("LANGFUSE_SECRET_KEY", "").strip())
        and os.getenv("LANGFUSE_BASE_URL", "").startswith("https://")
    )
    if DEMO_MODE:
        deep_agent_enabled = False
        deep_agent_status = "disabled"
        model_status = "demo_replay"
        try:
            from backend.services.llm import demo_recordings_status
            demo_status = demo_recordings_status()
        except Exception:
            demo_status = "invalid"
    else:
        try:
            deep_agent_enabled = _deep_agent_enabled()
            deep_agent_status = "enabled" if deep_agent_enabled else "disabled"
        except ComponentNotConfigured:
            deep_agent_enabled = False
            deep_agent_status = "INVALID_CONFIG"
        model_status = "configured" if model_configured else "NOT_CONFIGURED"
        demo_status = "disabled"
    try:
        multi_agent_enabled = _multi_agent_enabled()
        multi_agent_status = "enabled" if multi_agent_enabled else "disabled"
    except ComponentNotConfigured:
        multi_agent_enabled = False
        multi_agent_status = "INVALID_CONFIG"
    if (
        deep_agent_status != "INVALID_CONFIG"
        and multi_agent_status != "INVALID_CONFIG"
        and deep_agent_enabled and multi_agent_enabled
    ):
        deep_agent_status = "INVALID_CONFIG"
        multi_agent_status = "INVALID_CONFIG"
    return {
        "stage": "WORKFLOW_CONFIGURED" if graph_ready else "WORKFLOW_NOT_CONFIGURED",
        "runtime_error": getattr(app.state, "workflow_error", None),
        "diagnostic_language": "Java",
        "semantic_accuracy": "NOT_MEASURED",
        "adapters": {
            "auth": "configured" if auth_configured else "NOT_CONFIGURED",
            "retriever": "wired" if graph_ready else "NOT_CONFIGURED",
            "model": model_status,
            "db_checkpointer": (
                "memory" if DEMO_MODE and graph_ready
                else "connected" if graph_ready else "NOT_CONFIGURED"
            ),
            "approval_store": (
                "disabled_in_demo" if DEMO_MODE
                else "connected" if graph_ready else "NOT_CONFIGURED"
            ),
            "deep_agent": deep_agent_status,
            "multi_agent": multi_agent_status,
            "langfuse": (
                "disabled_in_demo" if DEMO_MODE
                else "configured" if langfuse_configured else "disabled_or_not_configured"
            ),
            "demo_recordings": demo_status,
        },
    }


def _runtime_context(
    *,
    approval_reviewer_id: str | None = None,
    memory_prompt: MemoryPrompt | None = None,
    orchestration_mode: str | None = None,
) -> dict[str, Any]:
    if orchestration_mode is None:
        deep_agent_enabled, multi_agent_enabled, orchestration_mode = (
            _orchestration_settings()
        )
    elif orchestration_mode in {"single_agent", "deep_agent", "g4_multi_agent"}:
        deep_agent_enabled = orchestration_mode == "deep_agent"
        multi_agent_enabled = orchestration_mode == "g4_multi_agent"
    else:
        raise ComponentNotConfigured("ORCHESTRATION_MODE")
    context = {
        "deep_agent_enabled": deep_agent_enabled,
        "multi_agent_enabled": multi_agent_enabled,
        "orchestration_mode": orchestration_mode,
        "deep_agent_run_usage": LLMRunUsage(max_attempts=3),
        "workflow_run_usage": LLMRunUsage(max_attempts=MAX_WORKFLOW_LLM_ATTEMPTS),
    }
    if DEMO_MODE:
        context["demo_source"] = "recorded"
    if approval_reviewer_id is not None:
        context["approval_reviewer_id"] = approval_reviewer_id
    if memory_prompt is not None:
        context["memory_context"] = memory_prompt.text
        context["memory_count"] = memory_prompt.count
        context["memory_characters"] = memory_prompt.characters
    return context


def _memory_prompt_for_request(request: Request, scope: Scope) -> MemoryPrompt:
    store = getattr(request.app.state, "memory_store", None)
    if store is None:
        logger.warning("memory_status=unavailable")
        return MemoryPrompt()
    try:
        items = store.list_for(user_id=scope.user_id, project_id=scope.project_id)
        return format_for_prompt(items)
    except MemoryStoreUnavailable as exc:
        logger.warning("memory_status=unavailable")
        log_db_error("MEMORY_STORE_UNAVAILABLE", exc)
        return MemoryPrompt()


def _require_memory_store(request: Request) -> MemoryStore:
    store = getattr(request.app.state, "memory_store", None)
    if store is None:
        raise HTTPException(status_code=503, detail={"code": "MEMORY_STORE_UNAVAILABLE"})
    return store


def _graph(request: Request):
    graph = getattr(request.app.state, "graph", None)
    if graph is None:
        component = getattr(request.app.state, "workflow_error", None) or "WORKFLOW_RUNTIME"
        raise ComponentNotConfigured(component)
    return graph


def _response(
    state: Mapping[str, Any],
    *,
    execution_id: str,
    mode: str,
    llm_attempts: int = 0,
    interrupted: bool = False,
    demo_source: str | None = None,
) -> RemediationResponse:
    draft = state.get("draft") if isinstance(state.get("draft"), Mapping) else {}
    hits = state.get("retrieval_hits", [])
    citation_by_id: dict[str, CitationResponse] = {}
    for hit in hits if isinstance(hits, list) else []:
        if not isinstance(hit, Mapping) or not isinstance(hit.get("chunk"), Mapping):
            continue
        chunk = hit["chunk"]
        chunk_id = chunk.get("chunk_id")
        if isinstance(chunk_id, str):
            citation_by_id[chunk_id] = CitationResponse(
                chunk_id=chunk_id,
                doc_id=chunk["doc_id"],
                page_index=chunk.get("page_index"),
                page_label=chunk.get("page_label"),
                document_version=chunk.get("document_version"),
                extraction_method=chunk.get("extraction_method", "parser"),
                **{key: chunk.get(key) for key in CitationMetadata.model_fields},
            )
    claims = []
    raw_claims = draft.get("claims", []) if isinstance(draft, Mapping) else []
    for claim in raw_claims if isinstance(raw_claims, list) else []:
        if not isinstance(claim, Mapping):
            continue
        citations = [
            citation_by_id[citation_id]
            for citation_id in claim.get("citation_ids", [])
            if citation_id in citation_by_id
        ]
        claims.append(ClaimResponse(text=claim["text"], citations=citations))

    status = state.get("status")
    if interrupted:
        status = "pending_approval"
    elif status not in {"no_result", "approved", "rejected"}:
        status = "no_result"
    routing_decision = (
        public_supervisor_decision(state.get("routing_decision"))
        if mode == "live" else None
    )
    multi_agent_error_type = (
        public_g4_error_type(state.get("multi_agent_error_type"))
        if mode == "live" else None
    )
    return RemediationResponse(
        status=status,
        execution_id=execution_id,
        draft_id=draft.get("draft_id") if isinstance(draft, Mapping) else None,
        claims=claims,
        failure_reason=state.get("failure_reason"),
        retrieval_hash=state.get("retrieval_hash") or None,
        deep_agent_status=state.get("deep_agent_status", "skipped"),
        deep_agent_attempts=state.get("deep_agent_attempts", 0),
        deep_agent_skip_reason=state.get("deep_agent_skip_reason"),
        multi_agent_status=state.get("multi_agent_status", "skipped"),
        multi_agent_error_type=multi_agent_error_type,
        routing_decision=routing_decision,
        llm_attempts=llm_attempts,
        mode=mode,
        demo_source=demo_source if mode == "demo" else None,
    )


def _invoke_workflow(
    graph, command, *, config, context, execution_id: str, user_id: str, route: str,
):
    """Group workflow nodes and record only the final bounded outcome summary."""
    try:
        with suppress_workflow_content(bool(context.get("memory_context"))), \
                observe("proj3.remediation.workflow") as span, trace_attributes(
            user_id=user_id, session_id=execution_id,
        ):
            context["trace_id"] = span.trace_id
            span.trace_metadata(
                run_id=uuid4().hex,
                query_id=execution_id,
                execution_id=execution_id,
                experiment_id="remediation-workflow",
                condition_id={
                    "single_agent": "deep-agent-disabled",
                    "deep_agent": "deep-agent-enabled",
                    "g4_multi_agent": "g4-multi-agent",
                }.get(
                    context.get("orchestration_mode"),
                    "deep-agent-enabled" if context.get("deep_agent_enabled")
                    else "deep-agent-disabled",
                ),
                phase="workflow_runtime",
                orchestration_mode=context.get(
                    "orchestration_mode",
                    "deep_agent" if context.get("deep_agent_enabled")
                    else "single_agent",
                ),
                started_at_utc=datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                environment=environment_name(),
                provenance_complete=False,
                is_official_evaluation=False,
            )
            span.metrics(
                route=route,
                memory_count=context.get("memory_count", 0),
                memory_characters=context.get("memory_characters", 0),
            )
            try:
                result = graph.invoke(command, config=config, context=context)
            except BaseException:
                span.workflow_result(final_status="unknown", result_status="error")
                raise
            if isinstance(result, Mapping):
                raw_status = result.get("status")
                if result.get("__interrupt__"):
                    final_status = "pending_approval"
                elif isinstance(raw_status, str):
                    final_status = raw_status
                else:
                    final_status = "unknown"
                if final_status not in {
                    "pending_approval", "no_result", "approved", "rejected",
                    "invalid_approval_decision",
                }:
                    final_status = "unknown"
                result_status = (
                    "success" if final_status in {"approved", "rejected"}
                    else "partial"
                )
                citations = result.get("citations")
                span.workflow_result(
                    final_status=final_status,
                    result_status=result_status,
                    failure_code=result.get("failure_reason"),
                    retrieval_attempts=result.get("retrieval_attempts"),
                    rewrite_count=result.get("rewrite_count"),
                    verification_retry_count=result.get("verification_retry_count"),
                    deep_agent_status=result.get("deep_agent_status"),
                    deep_agent_attempts=result.get("deep_agent_attempts"),
                    multi_agent_status=result.get("multi_agent_status"),
                    multi_agent_attempts=result.get("multi_agent_attempts"),
                    multi_agent_error_type=result.get("multi_agent_error_type"),
                    citation_refs=citations if isinstance(citations, (list, tuple)) else None,
                )
            else:
                span.workflow_result(final_status="unknown", result_status="error")
            return result
    finally:
        flush_observations(timeout=0)


@app.put("/v1/memories", response_model=MemoryItem, responses=API_ERROR_RESPONSES)
def save_memory(
    payload: MemoryWriteRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(current_principal),
) -> MemoryItem:
    if payload.kind == "project_context":
        scope = principal.scope_for(payload.project_id or "")
        memory_project_id = scope.project_id
    else:
        memory_project_id = "*"
    store = _require_memory_store(request)
    try:
        row = store.save(
            user_id=principal.user_id,
            project_id=memory_project_id,
            kind=payload.kind,
            key=payload.key,
            value=payload.value,
        )
    except InvalidMemoryValue as exc:
        raise HTTPException(status_code=422, detail={"code": str(exc)}) from exc
    except MemoryLimitExceeded as exc:
        raise HTTPException(status_code=422, detail={"code": str(exc)}) from exc
    except MemoryStoreUnavailable as exc:
        logger.warning("memory_status=unavailable")
        log_db_error("MEMORY_STORE_UNAVAILABLE", exc)
        raise HTTPException(
            status_code=503, detail={"code": "MEMORY_STORE_UNAVAILABLE"},
        ) from exc
    return MemoryItem(**row)


@app.get("/v1/memories", response_model=MemoryListResponse, responses=API_ERROR_RESPONSES)
def list_memories(
    request: Request,
    project_id: str | None = Query(default=None, min_length=1, max_length=128),
    principal: AuthenticatedPrincipal = Depends(current_principal),
) -> MemoryListResponse:
    if project_id is not None:
        principal.scope_for(project_id)
    store = _require_memory_store(request)
    try:
        rows = store.list_for(user_id=principal.user_id, project_id=project_id)
    except MemoryStoreUnavailable as exc:
        logger.warning("memory_status=unavailable")
        log_db_error("MEMORY_STORE_UNAVAILABLE", exc)
        raise HTTPException(
            status_code=503, detail={"code": "MEMORY_STORE_UNAVAILABLE"},
        ) from exc
    return MemoryListResponse(items=[MemoryItem(**row) for row in rows])


@app.delete("/v1/memories/{kind}/{key}", status_code=204, responses=API_ERROR_RESPONSES)
def delete_memory(
    kind: Literal["project_context", "answer_preference"],
    key: str,
    request: Request,
    project_id: str | None = Query(default=None, min_length=1, max_length=128),
    principal: AuthenticatedPrincipal = Depends(current_principal),
) -> Response:
    if not key or len(key) > 128:
        raise HTTPException(status_code=422, detail={"code": "MEMORY_KEY_INVALID"})
    if kind == "project_context":
        if project_id is None:
            raise HTTPException(status_code=422, detail={"code": "PROJECT_ID_REQUIRED"})
        scope = principal.scope_for(project_id)
        memory_project_id = scope.project_id
    else:
        if project_id is not None:
            raise HTTPException(
                status_code=422,
                detail={"code": "ANSWER_PREFERENCE_IS_ACCOUNT_SCOPED"},
            )
        memory_project_id = "*"
    store = _require_memory_store(request)
    try:
        deleted = store.delete(
            user_id=principal.user_id,
            project_id=memory_project_id,
            kind=kind,
            key=key,
        )
    except MemoryStoreUnavailable as exc:
        logger.warning("memory_status=unavailable")
        log_db_error("MEMORY_STORE_UNAVAILABLE", exc)
        raise HTTPException(
            status_code=503, detail={"code": "MEMORY_STORE_UNAVAILABLE"},
        ) from exc
    if not deleted:
        raise HTTPException(status_code=404, detail={"code": "MEMORY_NOT_FOUND"})
    return Response(status_code=204)


@app.post(
    "/v1/remediation/answer",
    response_model=RemediationResponse,
    responses=API_ERROR_RESPONSES,
)
def start_remediation(
    payload: RemediationRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(current_principal),
) -> RemediationResponse:
    scope = principal.scope_for(payload.project_id)
    if payload.code_analysis_required:
        if not isinstance(payload.code_snippet, str) or not payload.code_snippet.strip():
            raise HTTPException(
                status_code=422,
                detail={"code": "CODE_SNIPPET_REQUIRED"},
            )
    execution_id = getattr(request.state, "execution_id", None) or uuid4().hex
    graph = _graph(request)
    memory_prompt = (
        MemoryPrompt() if DEMO_MODE
        else _memory_prompt_for_request(request, scope)
    )
    context = _runtime_context(memory_prompt=memory_prompt)
    if getattr(request.state, "workflow_task_locked", False) is True:
        context["task_locked"] = True  # 업무 화면 호출만. 요청 JSON으로는 켤 수 없다
    if DEMO_MODE:
        context["demo_request"] = {
            "task": payload.task,
            "question": payload.finding_text,
            "code_snippet": payload.code_snippet,
        }
    try:
        result = _invoke_workflow(
            graph,
            {
                "task": payload.task,
                "question": payload.finding_text,
                "code_snippet": payload.code_snippet,
                "scope": scope.model_dump(),
            },
            config=project_checkpoint_config(scope, execution_id),
            context=context,
            execution_id=execution_id,
            user_id=principal.user_id,
            route="remediation_answer",
        )
    except LLMCallBudgetExceeded as exc:
        raise HTTPException(status_code=429, detail={"code": exc.code}) from exc
    except ComponentNotConfigured:
        raise
    except Exception as exc:
        logger.warning("remediation_answer_failed error_type=%s", type(exc).__name__)
        raise HTTPException(status_code=502, detail={"code": "WORKFLOW_EXECUTION_FAILED"}) from exc
    finally:
        request.state.trace_id = context.get("trace_id")
    if not isinstance(result, Mapping):
        raise HTTPException(status_code=502, detail={"code": "WORKFLOW_RESULT_INVALID"})
    return _response(
        result,
        execution_id=execution_id,
        mode="demo" if DEMO_MODE else "live",
        llm_attempts=context["workflow_run_usage"].snapshot()["attempts"],
        interrupted=bool(result.get("__interrupt__")),
        demo_source=context.get("demo_source") if DEMO_MODE else None,
    )


@app.post(
    "/v1/remediation/answer/{execution_id}/approval",
    response_model=RemediationResponse,
    responses=API_ERROR_RESPONSES,
)
def resume_approval(
    execution_id: str,
    payload: ApprovalRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(current_principal),
) -> RemediationResponse:
    if (len(execution_id) != 32
            or any(character not in "0123456789abcdef" for character in execution_id)):
        raise HTTPException(status_code=422, detail={"code": "EXECUTION_ID_INVALID"})
    if "project_reviewer" not in principal.roles:
        raise HTTPException(status_code=403, detail={"code": "REVIEWER_ROLE_REQUIRED"})
    scope: Scope = principal.scope_for(payload.project_id)
    if DEMO_MODE:
        raise HTTPException(status_code=409, detail={"code": "DEMO_RESULT_NOT_APPROVABLE"})
    graph = _graph(request)
    config = project_checkpoint_config(scope, execution_id)
    # 같은 실행에 승인·반려가 동시에 들어와도 하나만 상태 확인부터 재개까지 진행한다.
    lock_key = "approval:" + config["configurable"]["thread_id"]
    with request.app.state.execution_lock(lock_key) as acquired:
        if not acquired:
            raise HTTPException(status_code=409, detail={"code": "APPROVAL_IN_PROGRESS"})
        return _resume_locked(graph, config, scope, execution_id, payload, principal)


def _resume_locked(
    graph,
    config,
    scope: Scope,
    execution_id: str,
    payload: ApprovalRequest,
    principal: AuthenticatedPrincipal,
) -> RemediationResponse:
    try:
        snapshot = graph.get_state(config)
    except Exception as exc:
        raise HTTPException(status_code=502, detail={"code": "WORKFLOW_STATE_UNAVAILABLE"}) from exc
    if not snapshot.values:
        raise HTTPException(status_code=404, detail={"code": "EXECUTION_NOT_FOUND"})
    try:
        stored_scope = Scope.model_validate(snapshot.values.get("scope"))
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=409, detail={"code": "EXECUTION_STATE_INVALID"}) from exc
    if stored_scope.project_id != scope.project_id:
        raise HTTPException(status_code=403, detail={"code": "EXECUTION_FORBIDDEN"})
    draft = snapshot.values.get("draft", {})
    if not isinstance(draft, Mapping) or draft.get("draft_id") != payload.draft_id:
        raise HTTPException(status_code=409, detail={"code": "DRAFT_ID_MISMATCH"})
    current_status = snapshot.values.get("status")
    if current_status in {"approved", "rejected"}:
        already_approved = current_status == "approved"
        if payload.approved is not already_approved:
            raise HTTPException(status_code=409, detail={"code": "DECISION_ALREADY_RECORDED"})
        return _response(
            snapshot.values,
            execution_id=execution_id,
            mode="live",
        )
    if not any(getattr(task, "interrupts", ()) for task in (snapshot.tasks or ())):
        raise HTTPException(status_code=409, detail={"code": "APPROVAL_NOT_PENDING"})

    stored_mode = snapshot.values.get("orchestration_mode")
    context = _runtime_context(
        approval_reviewer_id=principal.user_id,
        orchestration_mode=stored_mode,
    )
    try:
        result = _invoke_workflow(
            graph,
            Command(resume={"approved": payload.approved, "draft_id": payload.draft_id}),
            config=config,
            context=context,
            execution_id=execution_id,
            user_id=principal.user_id,
            route="remediation_approval",
        )
    except LLMCallBudgetExceeded as exc:
        raise HTTPException(status_code=429, detail={"code": exc.code}) from exc
    except ComponentNotConfigured:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail={"code": "WORKFLOW_EXECUTION_FAILED"}) from exc
    if not isinstance(result, Mapping):
        raise HTTPException(status_code=502, detail={"code": "WORKFLOW_RESULT_INVALID"})
    return _response(
        result,
        execution_id=execution_id,
        mode="live",
        llm_attempts=context["workflow_run_usage"].snapshot()["attempts"],
        interrupted=bool(result.get("__interrupt__")),
    )
