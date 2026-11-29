"""Replay adapters, deterministic retrieval, and cited fallback checks."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

import pytest
from backend.contracts import Scope
from backend.graph.checkpointing import project_checkpoint_config
from backend.graph.build import build_graph
from backend.rag.retrieve import retrieve
from backend.services import llm


def test_retrieval_snapshot_is_stable_across_python_hash_seeds():
    root = Path(__file__).resolve().parents[1]
    script = """
from backend.rag.retrieve import retrieve
from backend.graph.retrieval import normalize_hits, retrieval_snapshot_hash
question = 'Java 외부 입력값으로 동적 SQL 질의를 만들 때의 SQL 삽입 보안약점과 안전한 조치 기준은?'
print(retrieval_snapshot_hash(normalize_hits(retrieve(question, k=5))))
"""
    hashes = []
    for seed in ("1", "29"):
        environment = os.environ.copy()
        environment["PYTHONHASHSEED"] = seed
        completed = subprocess.run(
            [sys.executable, "-c", script], cwd=root, env=environment,
            capture_output=True, text=True, check=True,
        )
        hashes.append(completed.stdout.strip())
    assert hashes[0] == hashes[1]


def test_llm_attempt_budget_is_checked_before_provider_adapter(monkeypatch):
    from pydantic import BaseModel
    from types import SimpleNamespace
    from backend.graph import llm_adapters

    class Output(BaseModel):
        value: str

    usage = llm.LLMRunUsage(max_attempts=1)
    usage.begin(model="already-used")
    monkeypatch.setattr(llm_adapters, "DEMO_MODE", False)
    monkeypatch.setattr(
        llm_adapters, "create_chat_model",
        lambda **_kwargs: pytest.fail("budget check happened after provider construction"),
    )

    with pytest.raises(llm.LLMCallBudgetExceeded):
        llm_adapters._invoke_structured(
            Output,
            prompt_name="map_standard",
            payload={"safe": "public"},
            replay_context={"task": "map_standard"},
            runtime=SimpleNamespace(context={"workflow_run_usage": usage}),
            max_tokens=100,
            demo_fallback=lambda: Output(value="fallback"),
        )
    assert usage.snapshot()["attempts"] == 1


@pytest.mark.parametrize(
    ("task", "question", "code_snippet"),
    [
        (
            "map_standard",
            "Java 외부 입력값으로 동적 SQL 질의를 만들 때의 SQL 삽입 보안약점과 안전한 조치 기준은?",
            None,
        ),
        (
            "fix_plan",
            "Java에서 외부 입력값을 동적으로 SQL 질의문에 넣는 SQL 삽입 취약점에 대한 수정 방법은?",
            'String id = request.getParameter("id"); String sql = "SELECT * FROM users WHERE id = \'" + id + "\'";',
        ),
        (
            "recheck_items",
            "Java SQL 쿼리에 외부 입력값을 넣을 때 SQL 삽입 방지와 입력값 검증 적용 여부를 점검할 항목은?",
            None,
        ),
    ],
)
def test_demo_without_record_uses_exact_cited_source_and_no_provider(
    task, question, code_snippet, monkeypatch,
):
    from backend.graph import llm_adapters
    from langgraph.checkpoint.memory import MemorySaver

    hits = retrieve(question, k=5)
    assert hits
    monkeypatch.setattr(llm_adapters, "DEMO_MODE", True)
    monkeypatch.setattr(llm_adapters, "replay_demo_output", lambda *_args: None)
    monkeypatch.setattr(
        llm_adapters, "create_chat_model",
        lambda **_kwargs: pytest.fail("demo mode attempted a provider call"),
    )
    runtime_context = {
        "deep_agent_enabled": False,
        "demo_source": "recorded",
        "demo_request": {
            "task": task,
            "question": question,
            "code_snippet": code_snippet,
        },
    }
    graph = build_graph(
        retriever=lambda _question, *, k: hits[:k],
        checkpointer=MemorySaver(),
        approval_recorder=lambda *_args: None,
        **llm_adapters.create_workflow_adapters(),
    )
    result = graph.invoke(
        {
            "task": task,
            "question": question,
            "code_snippet": code_snippet,
            "scope": Scope(user_id="g2-test", project_id="public-demo").model_dump(),
        },
        config=project_checkpoint_config(
            Scope(user_id="g2-test", project_id="public-demo"), uuid4().hex,
        ),
        context=runtime_context,
    )

    assert result["status"] != "no_result"
    assert runtime_context["demo_source"] == "extractive"
    assert result["draft"]["claims"]
    chunks = {
        hit["chunk"]["chunk_id"]: hit["chunk"]["text"]
        for hit in result["retrieval_hits"]
    }
    for claim in result["draft"]["claims"]:
        assert claim["citation_ids"]
        assert all(
            claim["text"] in chunks[citation_id]
            for citation_id in claim["citation_ids"]
        )
