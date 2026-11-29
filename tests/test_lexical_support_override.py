"""RF-03: 원문을 거의 옮긴 주장에 대한 검증기 반려는 오판으로 보고 무시한다."""
from hashlib import sha256
from types import SimpleNamespace

import pytest

from backend.contracts import Draft
from backend.graph import llm_adapters
from backend.graph.retrieval import normalize_hits

SOURCE = "입력값에 대해서 문자열 치환 함수를 이용하여 스크립트 문자열을 제거하거나, JSTL을 이용하여 출력하는 것이 안전하다."
NEAR_COPY = "문자열 치환 함수로 스크립트 문자열을 제거하거나 JSTL을 이용하여 출력하는 것이 안전하다."
UNRELATED = "다운로드 파일은 무결성 검사를 수행하고 실패하면 오류 메시지를 출력한다."


def _hits():
    return normalize_hits([{
        "chunk_id": "c1", "doc_id": "synthetic", "source_sha256": "a" * 64, "text": SOURCE,
        "text_sha256": sha256(SOURCE.encode()).hexdigest(), "rank": 1, "score": 1.0,
        "retrieval_method": "synthetic",
    }])


def _verify(monkeypatch, claims, decision):
    monkeypatch.setattr(llm_adapters, "DEMO_MODE", False)
    monkeypatch.setattr(llm_adapters, "_invoke_structured",
                        lambda schema, **_kw: schema.model_validate(decision))
    verifier = llm_adapters.create_workflow_adapters()["verifier"]
    draft = Draft(draft_id="d", claims=[{"text": t, "citation_ids": ["c1"]} for t in claims])
    return verifier(draft=draft, question="XSS 조치?", task="fix_plan", retrieval_hits=_hits(),
                    runtime=SimpleNamespace(context={}))


def test_threshold_separates_near_copy_from_unrelated():
    assert llm_adapters._lexical_support(NEAR_COPY, [SOURCE]) >= llm_adapters.LEXICAL_SUPPORT_THRESHOLD
    assert llm_adapters._lexical_support(UNRELATED, [SOURCE]) < llm_adapters.LEXICAL_SUPPORT_THRESHOLD
    assert llm_adapters._lexical_support("", [SOURCE]) == 0.0


def test_rejection_only_on_near_copy_claim_becomes_valid(monkeypatch):
    result = _verify(monkeypatch, [NEAR_COPY], {
        "valid": False, "reason": "mismatch",
        "issues": [{"kind": "citation_mismatch", "claim_number": 1, "citation_number": 1}]})
    assert result == {"valid": True, "reason": "LEXICAL_SUPPORT_OVERRIDE"}


def test_issue_on_unrelated_claim_is_kept(monkeypatch):
    result = _verify(monkeypatch, [NEAR_COPY, UNRELATED], {
        "valid": False, "reason": "claims",
        "issues": [{"kind": "unsupported_claim", "claim_number": 1},
                   {"kind": "unsupported_claim", "claim_number": 2}]})
    assert result["valid"] is False
    assert result["issues"] == [{"kind": "unsupported_claim", "claim_number": 2}]


def test_missing_requirement_blocks_override(monkeypatch):
    result = _verify(monkeypatch, [NEAR_COPY], {
        "valid": False, "reason": "missing",
        "issues": [{"kind": "unsupported_claim", "claim_number": 1},
                   {"kind": "missing_requirement", "requirement": "remediation"}]})
    assert result["valid"] is False
    assert result["issues"] == [{"kind": "missing_requirement", "requirement": "remediation"}]


@pytest.mark.parametrize("issues", [[]])
def test_rejection_without_issues_is_not_overridden(monkeypatch, issues):
    result = _verify(monkeypatch, [NEAR_COPY], {"valid": False, "reason": "no detail", "issues": issues})
    assert result == {"valid": False, "reason": "no detail"}
