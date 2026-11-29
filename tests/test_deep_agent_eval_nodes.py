from hashlib import sha256
from types import SimpleNamespace
import json

from pydantic import ValidationError

from backend.contracts import Chunk, RetrievalHit
from backend.graph import deep_agent_eval_nodes as nodes
from backend.services.llm import LLMRunUsage


class _SequenceStructuredOutput:
    def __init__(self, results):
        self.results = list(results)
        self.messages = []

    def invoke(self, messages, config=None):
        self.messages.append(messages)
        result = self.results.pop(0)
        if isinstance(result, BaseException):
            raise result
        return result


class _FakeChatModel:
    def __init__(self, structured):
        self.structured = structured

    def with_structured_output(self, schema, method=None):
        self.schema = schema
        self.method = method
        return self.structured


def _runtime():
    return SimpleNamespace(context={"deep_agent_batch_usage": LLMRunUsage(max_attempts=8)})


def _missing_citation_error():
    try:
        nodes._DraftContent.model_validate({
            "claims": [{"text": "private invalid value MUST_NOT_BE_RECORDED"}],
            "retest_items": [],
        })
    except ValidationError as exc:
        return exc
    raise AssertionError("fixture must fail because citation_ids is required")


def _hit():
    text = "PreparedStatement에 바인딩 변수를 사용한다."
    return RetrievalHit(
        chunk=Chunk(
            chunk_id="doc-1-c00001",
            doc_id="doc-1",
            source_sha256="a" * 64,
            text=text,
            start=0,
            end=len(text),
            text_sha256=sha256(text.encode()).hexdigest(),
            page_index=1,
            document_version="v1",
        ),
        rank=1,
        score=0.9,
        retrieval_method="rrf",
    )


def _state(**overrides):
    state = {
        "task": "fix_plan",
        "question": "SQL 삽입 문제를 어떻게 수정하나요?",
        "code_snippet": "query = \"SELECT * FROM users WHERE id='\" + id;",
        "retrieval_hits": [_hit()],
        "analysis_memo": None,
        "draft": {
            "draft_id": "draft-1",
            "claims": [{
                "text": "PreparedStatement에 바인딩 변수를 사용한다.",
                "citation_ids": ["doc-1-c00001"],
            }],
            "retest_status": "NOT_PERFORMED",
        },
        "draft_retest_items": ["바인딩 값을 적용해 SQL을 재검사한다."],
    }
    state.update(overrides)
    return state


def test_demo_writer_does_not_call_a_model(monkeypatch):
    monkeypatch.setattr(nodes, "DEMO_MODE", True)

    def forbidden_model(*args, **kwargs):
        raise AssertionError("demo mode must not create a provider model")

    monkeypatch.setattr(nodes, "create_chat_model", forbidden_model)
    result = nodes.write_common_draft_node(_state(), SimpleNamespace(context={}))

    assert result == {
        "draft": None,
        "draft_retest_items": [],
        "draft_status": "demo",
        "draft_error_type": None,
        "draft_diagnostics": None,
        "draft_schema_repair_attempts": 0,
    }


def test_demo_verifier_checks_structure_but_marks_semantics_unchecked(monkeypatch):
    monkeypatch.setattr(nodes, "DEMO_MODE", True)
    result = nodes.verify_common_draft_node(_state(), SimpleNamespace(context={}))

    assert result["verification_result"]["passed"] is True
    assert result["verification_result"]["status"] == "demo_structural_only"
    assert result["verification_result"]["semantic_check_performed"] is False


def test_verifier_rejects_citation_outside_retrieval_snapshot(monkeypatch):
    monkeypatch.setattr(nodes, "DEMO_MODE", True)
    result = nodes.verify_common_draft_node(
        _state(draft={
            "draft_id": "draft-1",
            "claims": [{"text": "주장", "citation_ids": ["not-in-snapshot"]}],
            "retest_status": "NOT_PERFORMED",
        }),
        SimpleNamespace(context={}),
    )

    assert result["verification_result"]["passed"] is False
    assert result["verification_result"]["status"] == "invalid_output"
    assert result["verification_result"]["error_type"] == "DRAFT_CITED_UNKNOWN_CHUNK"


def test_writer_repairs_missing_citation_ids_once_and_records_safe_paths(monkeypatch):
    structured = _SequenceStructuredOutput([
        _missing_citation_error(),
        {
            "claims": [{
                "text": "PreparedStatement에 바인딩 변수를 사용한다.",
                "citation_ids": ["doc-1-c00001"],
            }],
            "retest_items": [],
        },
    ])
    chat = _FakeChatModel(structured)
    monkeypatch.setattr(nodes, "DEMO_MODE", False)
    monkeypatch.setattr(nodes, "create_chat_model", lambda **kwargs: chat)

    result = nodes.write_common_draft_node(_state(), _runtime())

    assert result["draft_status"] == "success"
    assert result["draft"]["claims"][0]["citation_ids"] == ["doc-1-c00001"]
    assert result["draft_schema_repair_attempts"] == 1
    repair_record = result["draft_diagnostics"]["schema_repairs"][0]
    assert repair_record["code"] == "OUTPUT_SCHEMA_INVALID"
    assert any(
        row["path"].endswith("citation_ids") and row["type"] == "missing"
        for row in repair_record["fields"]
    )
    assert "MUST_NOT_BE_RECORDED" not in repr(result)
    repair_payload = json.loads(structured.messages[1][1].content)
    assert repair_payload["schema_repair_diagnostics"]["code"] == "OUTPUT_SCHEMA_INVALID"
    assert "citation_ids" in structured.messages[1][0].content
    assert len(structured.messages) == 2


def test_writer_stops_after_one_failed_schema_repair(monkeypatch):
    error = _missing_citation_error()
    structured = _SequenceStructuredOutput([error, error])
    chat = _FakeChatModel(structured)
    monkeypatch.setattr(nodes, "DEMO_MODE", False)
    monkeypatch.setattr(nodes, "create_chat_model", lambda **kwargs: chat)

    result = nodes.write_common_draft_node(_state(), _runtime())

    assert result["draft"] is None
    assert result["draft_status"] == "schema_invalid"
    assert result["draft_error_type"] == "ValidationError"
    assert result["draft_schema_repair_attempts"] == 1
    assert result["draft_diagnostics"]["schema_repairs"][0]["code"] == "OUTPUT_SCHEMA_INVALID"
    assert result["draft_diagnostics"]["final_error"]["code"] == "OUTPUT_SCHEMA_INVALID"
    assert "MUST_NOT_BE_RECORDED" not in repr(result)
    assert len(structured.messages) == 2


def test_verifier_derives_unsupported_indexes_from_per_item_reviews(monkeypatch):
    decision = {
        "claim_reviews": [{
            "claim_index": 0,
            "supported": False,
            "evidence_basis": "code_and_candidate_chunks",
            "reason": "The cited source does not support the security conclusion.",
        }],
        "retest_item_reviews": [{
            "retest_item_index": 0,
            "supported": True,
            "evidence_basis": "code_and_candidate_chunks",
            "reason": "The check matches the supplied code and evidence.",
        }],
    }
    structured = _SequenceStructuredOutput([decision])
    chat = _FakeChatModel(structured)
    monkeypatch.setattr(nodes, "DEMO_MODE", False)
    monkeypatch.setattr(nodes, "create_chat_model", lambda **kwargs: chat)

    result = nodes.verify_common_draft_node(_state(), _runtime())["verification_result"]

    assert result["status"] == "rejected"
    assert result["passed"] is False
    assert result["unsupported_claim_indexes"] == [0]
    assert result["unsupported_retest_item_indexes"] == []
    assert result["claim_reviews"][0]["claim_index"] == 0
    assert result["reason"].startswith("Claim 0:")
    assert "code-specific" in structured.messages[0][0].content


def test_verifier_fails_closed_when_review_coverage_is_incomplete(monkeypatch):
    decision = {
        "claim_reviews": [],
        "retest_item_reviews": [{
            "retest_item_index": 0,
            "supported": True,
            "evidence_basis": "candidate_chunks",
            "reason": "Supported by the cited chunk.",
        }],
    }
    structured = _SequenceStructuredOutput([decision])
    chat = _FakeChatModel(structured)
    monkeypatch.setattr(nodes, "DEMO_MODE", False)
    monkeypatch.setattr(nodes, "create_chat_model", lambda **kwargs: chat)

    result = nodes.verify_common_draft_node(_state(), _runtime())["verification_result"]

    assert result["status"] == "invalid_output"
    assert result["passed"] is False
    assert result["unsupported_claim_indexes"] == [0]
    assert result["error_type"] == "VERIFIER_REVIEW_CONTRACT_INVALID"


def test_verifier_treats_no_evidence_basis_as_unsupported_and_preserves_raw_verdict(monkeypatch):
    decision = {
        "claim_reviews": [{
            "claim_index": 0,
            "supported": True,
            "evidence_basis": "candidate_chunks",
            "reason": "The claim is supported by the cited chunk.",
        }],
        "retest_item_reviews": [{
            "retest_item_index": 0,
            "supported": True,
            "evidence_basis": "none",
            "reason": "The proposed check has no supplied evidence.",
        }],
    }
    structured = _SequenceStructuredOutput([decision])
    chat = _FakeChatModel(structured)
    monkeypatch.setattr(nodes, "DEMO_MODE", False)
    monkeypatch.setattr(nodes, "create_chat_model", lambda **kwargs: chat)

    result = nodes.verify_common_draft_node(_state(), _runtime())["verification_result"]

    assert result["status"] == "rejected"
    assert result["passed"] is False
    assert result["unsupported_claim_indexes"] == []
    assert result["unsupported_retest_item_indexes"] == [0]
    review = result["retest_item_reviews"][0]
    assert review["model_supported"] is True
    assert review["supported"] is False
    assert review["evidence_basis"] == "none"
    assert review["contract_adjustment"] is not None
    assert "effective verdict is unsupported" in result["reason"]
