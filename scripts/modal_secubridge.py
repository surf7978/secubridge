"""Deploy the personal portfolio and its live public-example workflow."""
import logging
from pathlib import Path
from time import monotonic, time

import modal


ROOT = Path(__file__).resolve().parents[1]
app = modal.App("secubridge-portfolio")
storage = modal.Dict.from_name("secubridge-portfolio-live-v1", create_if_missing=True)
trace_secret = modal.Secret.from_name("secubridge-langfuse-jp")
model_secret = modal.Secret.from_name("secubridge-model-client")

web_image = (
    modal.Image.debian_slim(python_version="3.12")
    .pip_install("fastapi>=0.115,<1")
    .env({"PYTHONPATH": "/app"})
    .workdir("/app")
    .add_local_dir(ROOT / "frontend/ui", "/app/frontend/ui")
)
for relative in (
    "backend/__init__.py", "backend/public_preview.py", "backend/portfolio_jobs.py",
    "backend/portfolio_retrieval.py", "backend/ui_assets.py", "backend/rag/__init__.py",
    "backend/rag/bm25.py", "data/chunks.jsonl", "evals/dataset_v2.jsonl", "scripts/modal_secubridge.py",
):
    web_image = web_image.add_local_file(ROOT / relative, f"/app/{relative}")

worker_image = (
    modal.Image.debian_slim(python_version="3.12")
    .pip_install_from_requirements(str(ROOT / "backend/requirements.txt"))
    .env({
        "PYTHONPATH": "/app",
        "LANGFUSE_ENABLED": "1",
        "LANGFUSE_ENVIRONMENT": "portfolio-live",
        "LANGFUSE_CAPTURE_GENERATION_CONTENT": "0",
        "LANGFUSE_CAPTURE_WORKFLOW_REVIEW": "0",
        "LANGGRAPH_STRICT_MSGPACK": "true",
        "DEMO_MODE": "0",
        "SECU_LLM_PROVIDER": "modal",
    })
    .workdir("/app")
    .add_local_dir(ROOT / "backend", "/app/backend", ignore=["**/__pycache__", "**/.env*", "**/*.pyc"])
)
for relative in ("data/chunks.jsonl", "data/manifest.jsonl", "frontend/ui/asset-map.json",
                 "scripts/modal_secubridge.py"):
    worker_image = worker_image.add_local_file(ROOT / relative, f"/app/{relative}")

_LOGGER = logging.getLogger(__name__)


def build_guest_graph(saver):
    from backend.graph.build import build_graph
    from backend.graph.llm_adapters import create_workflow_adapters

    # Public approvals are committed to the demo store after the graph resumes.
    return build_graph(checkpointer=saver, approval_recorder=lambda *_: None, **create_workflow_adapters())


def public_sources(result):
    sources = {}
    for hit in result.get("retrieval_hits", ()):
        chunk = hit["chunk"]
        if chunk.get("visibility", "public") != "public" or not chunk.get("text"):
            continue
        start, end = chunk.get("page_start"), chunk.get("page_end")
        page = f"{start}~{end}쪽" if start and end and end > start else f"{start}쪽" if start else None
        sources[chunk["chunk_id"]] = {
            "chunk_id": chunk["chunk_id"], "title": chunk.get("document_title") or "공식 문서",
            "page": chunk.get("page_label") or page, "text": chunk["text"],
        }
    return sources


def public_claims(draft, visible):
    claims = {}
    for claim in draft.claims:
        sources = [
            visible[citation.chunk_id]
            for citation in claim.citations
            if citation.chunk_id in visible and citation.document_title
        ]
        if sources and len(sources) == len(claim.citations):
            current = claims.setdefault(claim.text.strip(), [])
            for source in sources:
                if source not in current:
                    current.append(source)
    return [{"text": text, "sources": citations} for text, citations in claims.items()]


def flush_trace():
    from backend.services.langfuse_service import get_client

    try:
        client = get_client()
        if client:
            client.flush()
    except Exception as exc:
        _LOGGER.warning("portfolio_trace_flush_failed error_type=%s", type(exc).__name__)


@app.function(
    image=worker_image, cpu=1, memory=2048, timeout=1100, max_containers=1,
    secrets=[model_secret, trace_secret], include_source=False,
)
def generate_live(key: tuple[str, str], submitted_at: float, question: str | None = None) -> None:
    worker_started = time()
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

    from backend.contracts import Scope
    from backend.graph.checkpointing import project_checkpoint_config
    from backend.main import _invoke_workflow, _response, _runtime_context
    from backend.portfolio_jobs import release_job
    from backend.portfolio_retrieval import EXAMPLE_QUESTION
    from backend.services.langfuse_service import observe
    from backend.services.llm import is_modal_model_call_failure, wait_for_modal_model

    _, job_id = key
    # Requests queued by the previous release supplied only the default question.
    question = question or EXAMPLE_QUESTION
    scope = Scope(user_id="public-portfolio-example", project_id="public-portfolio-example")
    config = project_checkpoint_config(scope, job_id)
    run_key = ("run", *key)
    model_seconds = None
    graph_started = None
    outcome = "unavailable"
    try:
        with observe("proj3.portfolio.live_workflow") as trace:
            storage.put(run_key, {"status": "preparing_model", "submitted_at": submitted_at})
            with observe("proj3.portfolio.model_ready") as model:
                model_seconds = wait_for_modal_model(timeout=620)
                model.metrics(route="private_qwen")
            storage.put(run_key, {"status": "generating", "submitted_at": submitted_at})
            graph_started = monotonic()
            saver = InMemorySaver()
            result = _invoke_workflow(
                build_guest_graph(saver),
                {"task": "map_standard", "question": question,
                 "code_snippet": None, "scope": scope.model_dump()},
                config=config, context=_runtime_context(orchestration_mode="single_agent"),
                execution_id=job_id, user_id=scope.user_id, route="portfolio_live_generation",
            )
            if not result.get("__interrupt__"):
                trace.workflow_result(final_status="no_result", result_status="partial")
                storage.put(run_key, {"status": "no_result"})
                outcome = "no_result"
                return

            draft = _response(result, execution_id=job_id, mode="live", interrupted=True)
            sources = public_sources(result)
            claims = public_claims(draft, sources)
            checkpoint = saver.get_tuple(config)
            if not claims or checkpoint is None or not draft.draft_id:
                raise RuntimeError("PORTFOLIO_DRAFT_INVALID")
            snapshot = {
                "parent_config": checkpoint.parent_config,
                "checkpoint": checkpoint.checkpoint,
                "metadata": checkpoint.metadata,
                "pending_writes": checkpoint.pending_writes,
                "draft_id": draft.draft_id,
                "trace_id": trace.trace_id,
                "span_id": trace.id,
            }
            storage.put(("snapshot", *key), JsonPlusSerializer().dumps_typed(snapshot))
            trace.workflow_result(final_status="pending_approval", result_status="partial")
            storage.put(run_key, {"status": "complete", "claims": claims, "sources": list(sources.values())})
            outcome = "complete"
            print(f"PORTFOLIO_LIVE_TRACE job={job_id} trace={trace.trace_id} claims={len(claims)}", flush=True)
    except Exception as exc:
        _LOGGER.warning("portfolio_live_failed error_type=%s", type(exc).__name__)
        failure = {"status": "unavailable"}
        if is_modal_model_call_failure(exc):
            # The synthetic terminal response carries no draft and stays server-side.
            failure["mock_result"] = {"status": "no_result", "claims": []}
            _LOGGER.info("portfolio_model_fallback job=%s", job_id)
        storage.put(run_key, failure)
    finally:
        graph_seconds = round(monotonic() - graph_started, 2) if graph_started is not None else None
        print(
            f"PORTFOLIO_LIVE_TIMING job={job_id} status={outcome} "
            f"queue_s={max(0, worker_started - submitted_at):.2f} "
            f"model_ready_s={model_seconds} graph_s={graph_seconds} "
            f"total_s={max(0, time() - submitted_at):.2f}",
            flush=True,
        )
        try:
            release_job(storage, key)
        finally:
            flush_trace()


@app.function(image=worker_image, cpu=1, memory=1536, timeout=80, max_containers=2,
              secrets=[model_secret, trace_secret], include_source=False)
def decide_live(key: tuple[str, str], decision: str) -> str:
    from collections import defaultdict
    from types import SimpleNamespace

    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
    from langgraph.types import Command

    from backend.contracts import Scope
    from backend.graph.checkpointing import project_checkpoint_config
    from backend.main import _invoke_workflow, _runtime_context
    from backend.services.langfuse_service import observe

    _, job_id = key
    stored = storage.get(("snapshot", *key))
    if stored is None:
        raise RuntimeError("PORTFOLIO_CHECKPOINT_EXPIRED")
    snapshot = JsonPlusSerializer().loads_typed(stored)
    scope = Scope(user_id="public-portfolio-example", project_id="public-portfolio-example")
    config = project_checkpoint_config(scope, job_id)
    saver = InMemorySaver()
    checkpoint = snapshot["checkpoint"]
    restored = saver.put(
        snapshot["parent_config"] or config, checkpoint, snapshot["metadata"], checkpoint["channel_versions"],
    )
    pending = defaultdict(list)
    for task_id, channel, value in snapshot["pending_writes"]:
        pending[task_id].append((channel, value))
    for task_id, writes in pending.items():
        saver.put_writes(restored, writes, task_id)

    parent = SimpleNamespace(trace_id=snapshot["trace_id"], id=snapshot["span_id"])
    try:
        with observe("proj3.portfolio.admin_review", parent=parent) as trace:
            result = _invoke_workflow(
                build_guest_graph(saver),
                Command(resume={"approved": decision == "approved", "draft_id": snapshot["draft_id"]}),
                config=config,
                context=_runtime_context(approval_reviewer_id="public-portfolio-reviewer",
                                         orchestration_mode="single_agent"),
                execution_id=job_id, user_id=scope.user_id, route="portfolio_admin_review",
            )
            if result.get("status") != decision:
                raise RuntimeError("PORTFOLIO_DECISION_INVALID")
            trace.workflow_result(final_status=decision, result_status="success")
            print(f"PORTFOLIO_LIVE_REVIEW job={job_id} trace={trace.trace_id} status={decision}", flush=True)
            return decision
    finally:
        flush_trace()


@app.function(image=web_image, cpu=0.5, memory=512, min_containers=0, max_containers=1,
              scaledown_window=15, include_source=False)
@modal.asgi_app(label="secubridge", requires_proxy_auth=False)
def web():
    from backend.public_preview import app as preview

    preview.state.storage = storage
    preview.state.launch = generate_live.spawn
    preview.state.decide = decide_live.remote
    return preview

