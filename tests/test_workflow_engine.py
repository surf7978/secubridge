"""Exercise existing workflow AC directly, without HTTP/auth or live providers."""
import base64
from uuid import uuid4
import pytest
from backend.services import llm
from backend.workflow.engine import Engine
from backend.workflow.models import ActionRequest, ProjectCreate
from backend.workflow.store import Store, WorkflowError, code_hash

ENV = {"technologies": {"Java": "17", "Spring": "5.3", "eGovFrame": "4.2", "MyBatis": "3.5"}, "security_requirements": "binding", "constraints": "no new libraries", "standard_document": "Synthetic", "standard_edition": "fixture-v1"}
BEFORE, AFTER = "SELECT * FROM users WHERE name = ${name}", "SELECT * FROM users WHERE name = #{name}"
FINDING = {"title": "MyBatis SQL injection", "description": "Synthetic finding", "before_code": BEFORE, "code_version": "before-v1", "binding_context": "VALUE", "parameter_type": "String"}
PROPOSAL = {"reason": "Use parameter binding", "conditions": "value position only", "after_code": AFTER, "citation_ids": ["known"], "application_reason": "separate input and SQL", "retest_items": "normal and hostile inputs", "unknowns": "compatibility unverified"}

@pytest.fixture
def workflow(tmp_path, monkeypatch):
    monkeypatch.delenv("WORKFLOW_LLM_ENABLED", raising=False)
    store = Store(tmp_path / "records.sqlite3")
    pid = store.create("owner", ProjectCreate(name="Synthetic", approval_policy="OWNER_ONLY"))["id"]
    hit = {"chunk_id": "known", "doc_id": "fixture", "source_path": "guide.md", "section": "binding", "text": "Synthetic evidence", "chunk_sha256": code_hash("Synthetic evidence")}
    return Engine(store, retriever=lambda question, k: [hit]), pid

def action(workflow, name, data=None, request=None, actor="owner"):
    engine, pid = workflow
    request = request or ActionRequest(expected_version=engine.store.read(pid, actor)["version"], request_id=uuid4().hex, data=data or {})
    return engine.execute(pid, actor, name, request)

def prepare(workflow):
    action(workflow, "environment", ENV)
    action(workflow, "finding", FINDING)
    action(workflow, "retrieve")
    action(workflow, "proposal", PROPOSAL)
    return action(workflow, "actual", {"code": AFTER, "code_version": "fix-v1", "change_summary": "synthetic change", "claimed_status": "COMPLETED"})

def evidence():
    return {"target_hash": code_hash(AFTER), "target_version": "fix-v1", "performed_at": "2026-01-01T00:00:00+00:00", "performed_by": "reported tester", "tool": "manual", "tool_version": "fixture-v1", "result": "PASSED", "summary": "user claim", "filename": "../evidence.txt", "content_base64": base64.b64encode(b"untrusted evidence").decode()}

def test_missing_conditions_and_disconnected_model_never_generate(workflow, monkeypatch):
    monkeypatch.setattr(llm, "complete", lambda *args, **kwargs: pytest.fail("provider must not run"))
    action(workflow, "finding", FINDING)
    with pytest.raises(WorkflowError) as error: action(workflow, "generate")
    assert error.value.code == "PROJECT_CONDITIONS_REQUIRED" and error.value.details["questions"]
    action(workflow, "environment", ENV)
    with pytest.raises(WorkflowError) as error: action(workflow, "generate")
    assert error.value.code == "MODEL_NOT_CONFIGURED"


@pytest.mark.parametrize("action_name", ["generate", "approve"])
def test_connected_store_cannot_bypass_langgraph_for_generation_or_approval(workflow, action_name):
    engine, pid = workflow
    engine.require_langgraph = True
    before = engine.store.read(pid, "owner")["version"]
    with pytest.raises(WorkflowError) as error:
        action(workflow, action_name)
    assert error.value.code == "LANGGRAPH_BRIDGE_NOT_CONFIGURED"
    assert engine.store.read(pid, "owner")["version"] == before

def test_citation_validation_does_not_save_invalid_proposal(workflow):
    action(workflow, "finding", FINDING)
    action(workflow, "retrieve")
    with pytest.raises(WorkflowError) as error: action(workflow, "proposal", {**PROPOSAL, "citation_ids": ["invented"]})
    assert error.value.code == "CITATION_NOT_IN_RETRIEVAL"
    assert workflow[0].view(workflow[1], "owner")["state"]["proposal"] is None

def test_evidence_approval_invalidation_and_precise_report_version(workflow):
    prepare(workflow)
    state = action(workflow, "retest", evidence())["state"]
    assert state["actual"]["code_hash"] == code_hash(AFTER)
    retest = state["retests"][-1]
    assert retest["provenance"] == "USER_PROVIDED_UNVERIFIED" and not retest["performed_by_verified"]
    assert "/" not in retest["filename"]
    result = action(workflow, "approve", {"note": "reviewed"})
    assert result["approval_current"]
    result = action(workflow, "environment", {**ENV, "constraints": "changed"})
    assert not result["approval_current"] and len(result["state"]["approvals"]) == 1
    result = action(workflow, "inspect")
    checks = {row["id"]: row for row in result["state"]["inspections"][-1]["items"]}
    assert checks["provenance"]["status"] == "미확인"
    target = result["version"]
    result = action(workflow, "report")
    report = result["state"]["reports"][-1]
    assert report["target_version"] == target and report["incomplete_count"] > 0
    blob = workflow[0].store.artifact(workflow[1], report["id"], "owner")["content"].decode()
    assert f'"target_version": {target}' in blob and "미확인" in blob
    assert Store(workflow[0].store.path).read(workflow[1], "owner")["version"] == result["version"]

def test_graph_reapproval_requires_a_changed_revision_and_current_approved_draft(workflow):
    from backend.workflow.graph_bridge import _decision_record, _review_input
    from backend.workflow.store import digest

    project = prepare(workflow)
    state = project["state"]
    draft = {"execution_id": "test-execution", "draft_id": "test-draft",
             "environment_hash": digest(state["environment"]), "finding_hash": digest(state["finding"])}
    state["graph_draft"] = draft
    first = _decision_record(project, "owner", draft, state, "초안 검토", "approved")
    state["approvals"] = [first]
    state["graph_decisions"] = [first]
    note = {"note": "새 증빙 검토"}

    with pytest.raises(WorkflowError, match="GRAPH_DECISION_ALREADY_RECORDED"):
        _review_input(state, "approve", note, allow_revision=True)
    state["retests"] = [evidence()]
    assert _review_input(state, "approve", note, allow_revision=True) == (note["note"], draft)
    state["graph_decisions"] = [{**first, "decision": "rejected"}]
    with pytest.raises(WorkflowError, match="GRAPH_DECISION_ALREADY_RECORDED"):
        _review_input(state, "approve", note, allow_revision=True)
    state["graph_decisions"] = [first]
    state["finding"]["description"] = "지적사항 변경"
    with pytest.raises(WorkflowError, match="GRAPH_DRAFT_STALE"):
        _review_input(state, "approve", note, allow_revision=True)


def test_stale_and_duplicate_actions_keep_versions_correct(workflow):
    engine, pid = workflow
    request = ActionRequest(expected_version=1, request_id="request-0001", data=ENV)
    first = action(workflow, "environment", request=request)
    assert action(workflow, "environment", request=request)["version"] == first["version"]
    with pytest.raises(WorkflowError) as error:
        action(workflow, "environment", request=request.model_copy(update={"request_id": "request-0002"}))
    assert error.value.code == "STALE_VERSION"
    with pytest.raises(WorkflowError) as error: engine.view(pid, "other")
    assert error.value.code == "PROJECT_ACCESS_DENIED"

@pytest.mark.parametrize("changes,code", [({"content_base64": "%%%"}, "INVALID_EVIDENCE_ENCODING"), ({"performed_at": "2999-01-01T00:00:00+00:00"}, "INVALID_RETEST_TIMESTAMP")])
def test_invalid_evidence_is_rejected_without_artifact(workflow, changes, code):
    prepare(workflow)
    with pytest.raises(WorkflowError) as error: action(workflow, "retest", {**evidence(), **changes})
    assert error.value.code == code
    assert workflow[0].view(workflow[1], "owner")["state"]["retests"] == []
