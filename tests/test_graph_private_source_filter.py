"""답변 그래프가 다른 프로젝트의 비공개 청크를 근거 후보에서 빼는지 확인한다 (TLIVE-03 TB-05 회귀)."""
from hashlib import sha256

import pytest
from langgraph.checkpoint.memory import MemorySaver

from backend.contracts import Scope
from backend.graph.build import build_graph

SELF, OTHER = "synthetic-project-self", "synthetic-project-other"


def _hit(chunk_id, text, rank, **extra):
    return {
        "chunk_id": chunk_id, "doc_id": chunk_id.rsplit("-c", 1)[0], "source_sha256": "a" * 64,
        "text": text, "text_sha256": sha256(text.encode("utf-8")).hexdigest(),
        "rank": rank, "score": 1.0 / rank, "retrieval_method": "synthetic", **extra,
    }


HITS = [
    _hit("private-other-c01", "Project-private rollout window for another project.", 1,
         visibility="project_private", project_id=OTHER),
    _hit("private-self-c01", "Project-private rollout window for this project.", 2,
         visibility="project_private", project_id=SELF),
    _hit("public-policy-c01", "Rollout windows are set per project.", 3),
]


def _run(retriever_hits):
    seen = []

    def grader(**kwargs):
        seen.append([h["chunk"]["chunk_id"] for h in kwargs["retrieval_hits"]])
        return {"sufficient": False, "reason": "synthetic stop"}

    graph = build_graph(
        task_router=lambda **kw: {"task": kw["requested_task"], "reason": "fixture route"},
        retriever=lambda _q, *, k: retriever_hits[:k],
        checkpointer=MemorySaver(),
        evidence_grader=grader,
        query_rewriter=lambda **_kwargs: None,
        approval_recorder=lambda *_args: None,
    )
    result = graph.invoke(
        {"task": "map_standard", "question": "What is the rollout window?",
         "scope": Scope(user_id="synthetic-user", project_id=SELF).model_dump()},
        config={"configurable": {"thread_id": "private-filter-" + str(len(retriever_hits))}},
    )
    return result, seen


def test_other_project_private_chunk_never_reaches_evidence_or_state():
    result, seen = _run(HITS)
    assert seen, "evidence grader should run"
    for ids in seen:
        assert "private-other-c01" not in ids
        assert ids == ["private-self-c01", "public-policy-c01"]
    assert all(h["chunk"]["chunk_id"] != "private-other-c01" for h in result.get("retrieval_hits", []))


def test_only_other_project_private_hits_leaves_no_candidates():
    result, seen = _run(HITS[:1])
    assert all(ids == [] for ids in seen)
    assert result.get("retrieval_hits", []) == []
