"""RF-04: 수정 후에도 반려되면 지적된 주장만 빼고 한 번 더 검증한다."""
from collections import Counter
from hashlib import sha256

from langgraph.checkpoint.memory import MemorySaver

from backend.graph.build import build_graph

CLAIM_1 = {"text": "PreparedStatement로 외부 입력값을 바인딩한다.", "citation_ids": ["chunk-a"]}
CLAIM_2 = {"text": "무결성 검사를 수행한다.", "citation_ids": ["chunk-b"]}


def _run(verdicts, *, writer_changes=True, task="fix_plan"):
    calls = Counter()
    seen_drafts = []
    text = "PreparedStatement binds SQL parameters."
    hits = [{
        "chunk_id": chunk_id, "doc_id": "synthetic-prune", "source_sha256": "a" * 64,
        "text": text, "text_sha256": sha256(text.encode()).hexdigest(),
        "rank": rank, "retrieval_method": "synthetic",
    } for rank, chunk_id in enumerate(("chunk-a", "chunk-b"), 1)]

    def writer(_state, **_kwargs):
        calls["draft"] += 1
        first = dict(CLAIM_1)
        if writer_changes and calls["draft"] > 1:
            first["text"] += " (수정)"
        return {"draft_id": f"draft-{calls['draft']}", "claims": [first, dict(CLAIM_2)]}

    def verify(*, draft, **_kwargs):
        calls["verify"] += 1
        seen_drafts.append([claim.text for claim in draft.claims])
        return verdicts[calls["verify"] - 1]

    graph = build_graph(
        task_router=lambda **kw: {"task": kw["requested_task"], "reason": "fixture"},
        retriever=lambda _q, *, k: hits[:k], checkpointer=MemorySaver(),
        evidence_grader=lambda **_kw: {"sufficient": True, "reason": "ok"},
        query_rewriter=lambda **_kw: "unused", standard_mapping_agent=writer,
        fix_plan_agent=writer, recheck_agent=writer, verifier=verify,
        approval_recorder=lambda *_a: None,
    )
    result = graph.invoke(
        {"task": task, "question": "SQL 삽입 조치?", "scope": {"user_id": "u", "project_id": "p"}},
        config={"configurable": {"thread_id": "prune"}},
        context={"deep_agent_enabled": False, "multi_agent_enabled": False},
    )
    return result, calls, seen_drafts


REJECT_2 = {"valid": False, "reason": "claim 2", "issues": [{"kind": "unsupported_claim", "claim_number": 2}]}
VALID = {"valid": True, "reason": "ok"}


def test_flagged_claim_is_removed_and_rest_reaches_approval():
    result, calls, seen = _run([REJECT_2, REJECT_2, VALID])
    assert calls == {"draft": 2, "verify": 3}
    assert len(seen[-1]) == 1 and seen[-1][0].startswith("PreparedStatement")
    assert result.get("__interrupt__")
    assert [claim["citation_ids"] for claim in result["draft"]["claims"]] == [["chunk-a"]]
    assert result["citations"] == ["chunk-a"]
    assert result["claims_pruned"] is True and result["pruned_claim_count"] == 1


def test_pruned_draft_rejected_again_fails_without_second_prune():
    result, calls, _ = _run([REJECT_2, REJECT_2, {"valid": False, "reason": "still bad",
                                                  "issues": [{"kind": "unsupported_claim", "claim_number": 1}]}])
    assert calls == {"draft": 2, "verify": 3}
    assert result["status"] == "no_result"
    assert result["failure_reason"] == "verification_failed"
    assert not result.get("__interrupt__")


def test_unchanged_draft_uses_previous_issues_then_reverifies_once():
    result, calls, seen = _run([REJECT_2, VALID], writer_changes=False, task="map_standard")
    assert calls == {"draft": 2, "verify": 2}
    assert len(seen[-1]) == 1
    assert result.get("__interrupt__")


def test_all_claims_flagged_keeps_original_failure_reason():
    both = {"valid": False, "reason": "all", "issues": [
        {"kind": "unsupported_claim", "claim_number": 1},
        {"kind": "citation_mismatch", "claim_number": 2},
    ]}
    result, calls, _ = _run([both], writer_changes=False)
    assert calls == {"draft": 2, "verify": 1}
    assert result["status"] == "no_result"
    assert result["failure_reason"] == "DRAFT_UNCHANGED"
    assert result["draft"] == {} and result["citations"] == []


def test_missing_requirement_only_is_not_pruned():
    missing = {"valid": False, "reason": "missing", "issues": [
        {"kind": "missing_requirement", "requirement": "remediation"}]}
    result, calls, _ = _run([missing, missing])
    assert calls == {"draft": 2, "verify": 2}
    assert result["failure_reason"] == "verification_failed"
