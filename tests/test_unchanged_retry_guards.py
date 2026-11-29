"""Unchanged retries stop; changed inputs and approval resume remain available."""
from collections import Counter
from hashlib import sha256

import pytest
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

from backend.graph.build import build_graph
from backend.graph.llm_adapters import _RewrittenQuery


def _pipeline(*, task="fix_plan", rewrite=None, revision=None, sufficient_after=1):
    calls = Counter()
    text = "PreparedStatement binds SQL parameters."
    hits = [{
        "chunk_id": chunk_id, "doc_id": "synthetic-retry",
        "source_sha256": "a" * 64, "text": text,
        "text_sha256": sha256(text.encode()).hexdigest(),
        "rank": rank, "retrieval_method": "synthetic",
    } for rank, chunk_id in enumerate(("chunk-a", "chunk-b"), 1)]

    def retrieve(_query, *, k):
        calls["retrieve"] += 1
        return hits[:k]

    def grade(**_kwargs):
        calls["grade"] += 1
        return {"sufficient": rewrite is None or calls["grade"] > sufficient_after, "reason": "review"}

    def rewriter(*, current_query, **_kwargs):
        calls["rewrite"] += 1
        return rewrite(current_query)

    def writer(_state, **_kwargs):
        calls["draft"] += 1
        changed = calls["draft"] > 1
        claim = {"text": "Use bound parameters.", "citation_ids": ["chunk-a"]}
        if changed and revision == "text":
            claim["text"] = "Bind the external input with PreparedStatement."
        if changed and revision in {"citation", "invalid_citation"}:
            claim["citation_ids"] = ["chunk-b" if revision == "citation" else "outside"]
        return {"draft_id": f"draft-{calls['draft']}", "claims": [claim]}

    def verify(**_kwargs):
        calls["verify"] += 1
        return {"valid": revision is None or calls["verify"] > 1, "reason": "original review"}

    graph = build_graph(
        task_router=lambda **kw: {"task": kw["requested_task"], "reason": "fixture route"},
        retriever=retrieve, checkpointer=MemorySaver(), evidence_grader=grade,
        query_rewriter=rewriter, standard_mapping_agent=writer,
        fix_plan_agent=writer, recheck_agent=writer, verifier=verify,
        approval_recorder=lambda *_args: calls.update(["approval"]),
    )
    config = {"configurable": {"thread_id": "offline-retry-guard"}}
    context = {"deep_agent_enabled": False, "multi_agent_enabled": False}
    result = graph.invoke({
        "task": task, "question": "How do I fix SQL injection?",
        "scope": {"user_id": "offline", "project_id": "offline"},
    }, config=config, context=context)
    return graph, config, context, result, calls


@pytest.mark.parametrize("padding", ["", " \n"])
def test_unchanged_query_stops_before_second_search_and_grade(padding):
    _, _, _, result, calls = _pipeline(rewrite=lambda query: padding + query + padding)
    assert calls == {"retrieve": 1, "grade": 1, "rewrite": 1}
    assert result["status"] == "no_result"
    assert result["failure_reason"] == "REWRITTEN_QUERY_UNCHANGED"
    assert result["evidence_reason"] == "review"
    assert not result.get("__interrupt__")


def test_changed_query_still_retrieves_and_reaches_approval():
    _, _, _, result, calls = _pipeline(rewrite=lambda query: query + " Java binding")
    assert calls == {"retrieve": 2, "grade": 2, "rewrite": 1, "draft": 1, "verify": 1}
    assert result.get("__interrupt__")
    assert len(result["retrieval_hits"]) == 2


def test_rewrite_back_to_original_stops_before_third_search():
    queries = iter(["Java parameter binding", "  How do I fix SQL injection?  "])
    _, _, _, result, calls = _pipeline(rewrite=lambda _query: next(queries), sufficient_after=2)
    assert calls == {"retrieve": 2, "grade": 2, "rewrite": 2}
    assert result["status"] == "no_result"
    assert result["failure_reason"] == "REWRITTEN_QUERY_REPEATED"


def test_second_distinct_rewrite_still_searches_and_reaches_approval():
    queries = iter(["Java parameter binding", "JDBC PreparedStatement parameters"])
    _, _, _, result, calls = _pipeline(rewrite=lambda _query: next(queries), sufficient_after=2)
    assert calls == {"retrieve": 3, "grade": 3, "rewrite": 2, "draft": 1, "verify": 1}
    assert result.get("__interrupt__")


@pytest.mark.parametrize("malformed", [False, True])
def test_invalid_rewrite_returns_a_controlled_reason(malformed):
    def rewrite(_query):
        if malformed:
            _RewrittenQuery.model_validate({})
        return " "

    _, _, _, result, calls = _pipeline(rewrite=rewrite)
    assert calls == {"retrieve": 1, "grade": 1, "rewrite": 1}
    assert result["status"] == "no_result"
    assert result["failure_reason"] == "REWRITTEN_QUERY_INVALID"
    assert result["rewrite_count"] == 1


@pytest.mark.parametrize("task", ["map_standard", "fix_plan", "recheck_items"])
def test_new_draft_id_without_claim_changes_does_not_repeat_verification(task):
    _, _, _, result, calls = _pipeline(task=task, revision="unchanged")
    assert calls == {"retrieve": 1, "grade": 1, "draft": 2, "verify": 1}
    assert result["status"] == "no_result"
    assert result["failure_reason"] == "DRAFT_UNCHANGED"
    assert result["verification_result"] == {"valid": False, "reason": "original review"}
    assert result["draft"] == {} and result["citations"] == []
    assert not result.get("__interrupt__")


@pytest.mark.parametrize("revision", ["text", "citation"])
def test_changed_claim_or_citation_is_verified_again(revision):
    _, _, _, result, calls = _pipeline(revision=revision)
    assert calls == {"retrieve": 1, "grade": 1, "draft": 2, "verify": 2}
    assert result.get("__interrupt__")
    assert result["verification_result"]["valid"] is True


def test_invalid_revision_keeps_existing_citation_failure():
    _, _, _, result, calls = _pipeline(revision="invalid_citation")
    assert result["failure_reason"] == "CITATION_OUTSIDE_CANDIDATES"
    assert calls["verify"] == 1
    assert not result.get("__interrupt__")


@pytest.mark.parametrize("approved", [True, False])
def test_passing_draft_and_approval_resume_do_not_repeat_work(approved):
    graph, config, context, result, calls = _pipeline()
    assert calls == {"retrieve": 1, "grade": 1, "draft": 1, "verify": 1}
    assert result.get("__interrupt__")
    before = dict(calls)
    resumed = graph.invoke(Command(resume={
        "approved": approved, "draft_id": result["draft"]["draft_id"],
    }), config=config, context=context)
    assert resumed["status"] == ("approved" if approved else "rejected")
    assert {key: calls[key] for key in before} == before
    assert calls["approval"] == int(approved)
