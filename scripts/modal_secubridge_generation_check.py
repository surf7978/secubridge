"""Verify the production chat adapter from a separate Modal CPU container."""

import os
from pathlib import Path
from secrets import token_hex
import time
from typing import Literal
from uuid import uuid4

import modal


ROOT = Path(__file__).resolve().parents[1]
image = (
    modal.Image.debian_slim(python_version="3.12")
    .pip_install_from_requirements(str(ROOT / "backend/requirements.txt"))
    .env({"PYTHONPATH": "/app", "LANGFUSE_ENABLED": "0"})
    .workdir("/app")
    .add_local_dir(ROOT / "backend", "/app/backend", ignore=["**/__pycache__", "**/.env*", "**/*.pyc"])
    .add_local_file(Path(__file__), "/app/scripts/modal_secubridge_generation_check.py")
)
app = modal.App("secubridge-model-adapter-check")
live_settings = {"DEMO_MODE": "0", "SECU_LLM_PROVIDER": "modal"}
model_secret = modal.Secret.from_name("secubridge-model-client")


def wait_for_model() -> float:
    from backend.services.llm import wait_for_modal_model

    elapsed = wait_for_modal_model()
    print(f"MODEL_READY_SECONDS {elapsed}", flush=True)
    return elapsed


@app.function(
    image=image, cpu=1, memory=1024, timeout=360, min_containers=0, max_containers=1,
    env=live_settings, secrets=[model_secret], include_source=False,
)
def check_generation() -> dict[str, str | float]:
    from pydantic import BaseModel
    from backend.services.llm import create_chat_model, structured_output_method

    class Decision(BaseModel):
        status: Literal["no_result", "draft"]
        reason: str

    model = create_chat_model(max_tokens=160, timeout=45.0, temperature=0, role="evidence")
    structured = model.with_structured_output(
        Decision, method=structured_output_method(model.model_name),
    )
    ready_seconds = wait_for_model()
    decision = structured.invoke([("human", "제공된 근거가 없으면 status는 no_result, "
                                   "reason은 근거가 부족하다는 한국어 문장으로 응답하세요. 제공된 근거: 없음.")])
    if decision.status != "no_result" or not decision.reason.strip():
        raise RuntimeError(f"GENERATION_ADAPTER_RESULT_INVALID status={decision.status}")
    verified = {"model": model.model_name, "ready_seconds": ready_seconds, **decision.model_dump()}
    print("MODEL_ADAPTER_SMOKE_RESULT", verified, flush=True)
    return verified


@app.local_entrypoint()
def smoke_generation():
    print(check_generation.remote())


workflow_image = image
for relative in ("data/chunks.jsonl", "data/manifest.jsonl", "db/02_user_memories.sql", "frontend/ui/asset-map.json"):
    workflow_image = workflow_image.add_local_file(ROOT / relative, f"/app/{relative}")


@app.function(
    image=workflow_image, cpu=1, memory=2048, timeout=650, min_containers=0, max_containers=1,
    env={**live_settings, "WORKFLOW_GRAPH_SCHEMA": "secubridge_graph",
         "DEEP_AGENT_ENABLED": "0", "MULTI_AGENT_ENABLED": "0"},
    secrets=[model_secret, modal.Secret.from_name("secubridge-postgres")], include_source=False,
)
def check_application() -> dict:
    import jwt
    from fastapi.testclient import TestClient
    from langgraph.checkpoint.postgres import PostgresSaver
    import psycopg

    from backend.contracts import Scope
    from backend.graph.checkpointing import project_checkpoint_config
    from backend.main import app as api
    from backend.services.personal_database import personal_database_url

    actor = f"modal-check-{uuid4().hex}"
    project = actor
    os.environ["AUTH_SECRET"] = token_hex(32)
    os.environ["DATABASE_URL"] = personal_database_url()
    token = jwt.encode(
        {"sub": actor, "project_ids": [project], "roles": ["project_reviewer"], "exp": int(time.time()) + 600},
        os.environ["AUTH_SECRET"], algorithm="HS256",
    )
    headers = {"Authorization": f"Bearer {token}"}
    config = None
    ready_seconds = wait_for_model()
    try:
        with TestClient(api) as client:
            assert api.state.graph is not None, "PERSONAL_WORKFLOW_RUNTIME_UNAVAILABLE"
            assert api.state.memory_store is not None, "PERSONAL_MEMORY_STORE_UNAVAILABLE"
            response = client.post("/v1/remediation/answer", headers=headers, json={
                "project_id": project, "task": "map_standard",
                "finding_text": "소프트웨어 개발보안 가이드의 SQL 삽입 항목에서 바인딩 변수를 사용하는 조치 기준은 무엇인가요?",
            })
            execution_id = response.headers.get("X-Execution-ID")
            if execution_id:
                config = project_checkpoint_config(Scope(user_id=actor, project_id=project), execution_id)
            payload = response.json()
            if response.status_code != 200:
                raise RuntimeError(f"WORKFLOW_HTTP_{response.status_code}: {payload.get('code')}")
            assert config and api.state.graph.get_state(config).values, "WORKFLOW_CHECKPOINT_MISSING"
            assert payload["mode"] == "live" and payload["llm_attempts"] > 0, "LIVE_CALL_MISSING"

        final_status = payload["status"]
        if final_status == "pending_approval":
            with TestClient(api) as client:
                response = client.post(f"/v1/remediation/answer/{execution_id}/approval", headers=headers, json={
                    "project_id": project, "draft_id": payload["draft_id"], "approved": True,
                })
                assert response.status_code == 200 and response.json()["status"] == "approved", "APPROVAL_FAILED"
                final_status = "approved"
        result = {
            "mode": payload["mode"], "status": final_status, "llm_attempts": payload["llm_attempts"],
            "claims": len(payload["claims"]), "failure_reason": payload["failure_reason"],
            "checkpoint_persisted": True, "model_ready_seconds": ready_seconds,
        }
        print("PERSONAL_WORKFLOW_SMOKE_RESULT", result, flush=True)
        return result
    finally:
        if config:
            with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as connection:
                connection.execute("SET search_path TO secubridge_graph")
                PostgresSaver(connection).delete_thread(config["configurable"]["thread_id"])
                connection.execute("DELETE FROM public.remediation_approval_history WHERE project_id = %s", (project,))


@app.local_entrypoint()
def smoke_application():
    print(check_application.remote())
