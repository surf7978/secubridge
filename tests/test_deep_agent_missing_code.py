"""Code-free fix plans skip Deep Agent and continue through the normal workflow."""
from hashlib import sha256

import pytest
from langgraph.checkpoint.memory import MemorySaver

from backend.contracts import Scope
from backend.graph import deep_agent
from backend.graph import llm_adapters
from backend.graph.build import build_graph
from backend.graph.retrieval import normalize_hits


def _retrieval_hit():
    text = "Java SQL 쿼리에는 PreparedStatement 바인딩 변수를 사용한다."
    return {
        "chunk_id": "synthetic-doc-c00001",
        "doc_id": "synthetic-doc",
        "source_sha256": "a" * 64,
        "text": text,
        "text_sha256": sha256(text.encode("utf-8")).hexdigest(),
        "rank": 1,
        "score": 1.0,
        "retrieval_method": "synthetic",
    }


def test_fix_plan_and_verifier_prompts_bound_claims_without_code():
    assert "코드가 없으면 특정 줄의 실제 결함을 단정하지" in llm_adapters._SYSTEM_PROMPTS["fix_plan"]
    assert "at most 300 characters" in llm_adapters._SYSTEM_PROMPTS["verify"]


@pytest.mark.parametrize("code_snippet", [None, "", " \n\t "])
def test_missing_code_skips_deep_agent_without_model_initialization(monkeypatch, code_snippet):
    monkeypatch.setattr(
        deep_agent, "create_chat_model",
        lambda **_kwargs: pytest.fail("Deep Agent must not initialize a model without code"),
    )
    result = deep_agent.run_deep_agent_node(
        {
            "task": "fix_plan",
            "question": "How should Java SQL injection be prevented?",
            "code_snippet": code_snippet,
            "retrieval_hits": [],
            "evidence_sufficient": True,
        },
        type("Runtime", (), {"context": {"deep_agent_enabled": True}})(),
    )

    assert result["deep_agent_status"] == "skipped"
    assert result["deep_agent_attempts"] == 0
    assert result["deep_agent_error_type"] is None
    assert result["deep_agent_skip_reason"] == "CODE_SNIPPET_MISSING"


def test_supplied_code_passes_missing_code_gate_without_provider_call(monkeypatch):
    def fail_model(**_kwargs):
        raise RuntimeError("TEST_MODEL_CONSTRUCTION")

    monkeypatch.setattr(deep_agent, "DEMO_MODE", False)
    monkeypatch.setattr(deep_agent, "create_chat_model", fail_model)
    result = deep_agent.run_deep_agent_node(
        {
            "task": "fix_plan",
            "question": "How should Java SQL injection be prevented?",
            "code_snippet": "String query = input;",
            "retrieval_hits": normalize_hits([_retrieval_hit()]),
            "evidence_sufficient": True,
        },
        type("Runtime", (), {"context": {"deep_agent_enabled": True}})(),
    )

    assert result["deep_agent_status"] == "failed"
    assert result["deep_agent_attempts"] == 0
    assert result["deep_agent_error_type"] == "RuntimeError"
    assert result["deep_agent_skip_reason"] is None


def test_code_free_request_continues_to_fix_plan_agent_and_approval(monkeypatch):
    writer_calls = []
    verifier_calls = []
    monkeypatch.setattr(
        deep_agent, "create_chat_model",
        lambda **_kwargs: pytest.fail("Deep Agent must not initialize a model without code"),
    )

    def fix_plan_agent(state, *, runtime, analysis_memo=None, verification_feedback=None):
        writer_calls.append({"code_snippet": state.get("code_snippet"), "memo": analysis_memo})
        return {
            "draft_id": "synthetic-draft",
            "claims": [{
                "text": "Use parameterized queries with the supported Java API.",
                "citation_ids": ["synthetic-doc-c00001"],
            }],
        }

    scope = Scope(user_id="synthetic-user", project_id="synthetic-project")
    def verifier(**kwargs):
        verifier_calls.append(kwargs)
        return True

    graph = build_graph(
        task_router=lambda **kw: {"task": kw["requested_task"], "reason": "fixture route"},
        retriever=lambda _question, *, k: [_retrieval_hit()][:k],
        checkpointer=MemorySaver(),
        evidence_grader=lambda **_kwargs: {"sufficient": True, "reason": "synthetic evidence"},
        query_rewriter=lambda **_kwargs: pytest.fail("sufficient evidence must not be rewritten"),
        fix_plan_agent=fix_plan_agent,
        verifier=verifier,
        approval_recorder=lambda *_args: None,
    )

    result = graph.invoke(
        {
            "task": "fix_plan",
            "question": "How should Java SQL injection be prevented?",
            "code_snippet": None,
            "scope": scope.model_dump(),
        },
        config={"configurable": {"thread_id": "missing-code-regression"}},
        context={"deep_agent_enabled": True},
    )

    assert result["deep_agent_status"] == "skipped"
    assert result["deep_agent_attempts"] == 0
    assert result["deep_agent_skip_reason"] == "CODE_SNIPPET_MISSING"
    assert len(writer_calls) == 1
    assert writer_calls[0] == {"code_snippet": None, "memo": None}
    assert verifier_calls[0]["code_snippet"] is None
    assert result.get("__interrupt__")
