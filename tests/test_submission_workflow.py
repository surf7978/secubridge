"""Synthetic single-case fixtures; never modifies frozen evaluation data."""
import base64
from concurrent.futures import ThreadPoolExecutor
import json
from uuid import uuid4
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from backend.workflow.api import install
from backend.workflow.engine import Engine
from backend.workflow.store import Store, code_hash

ENV = {"technologies": {"Java":"17", "Spring":"5.3", "eGovFrame":"4.2", "MyBatis":"3.5"},
       "security_requirements":"SQL 구문과 입력값 분리", "constraints":"새 라이브러리 추가 금지", "standard_document":"팀 적용 기준", "standard_edition":"2026-10"}
BEFORE = '<select>SELECT * FROM users WHERE name = ${name}</select>'
AFTER = '<select>SELECT * FROM users WHERE name = #{name}</select>'
FINDING = {"title":"MyBatis SQL 삽입", "description":"동적 문자열 치환 검토", "before_code":BEFORE, "code_version":"before-v1", "binding_context":"VALUE", "parameter_type":"String"}
PROPOSAL = {"reason":"매개변수 바인딩 검토", "conditions":"문자열 값 바인딩 위치", "after_code":AFTER,
            "citation_ids":["known"], "application_reason":"입력값과 SQL 구조를 분리하는 주장 검토", "retest_items":"정상 조회와 구문 입력 검사", "unknowns":"호환성 확인 전"}


def retrieved(question, *, k):
    return [{"chunk_id":"known", "doc_id":"fixture", "source_path":"guide.md", "section":"매개변수", "text":"Synthetic source <script>alert(1)</script>",
             "chunk_sha256":code_hash("Synthetic source <script>alert(1)</script>"), "visibility":"project_private", "project_id": CURRENT_PROJECT[0]}]


CURRENT_PROJECT = [""]


@pytest.fixture
def setup(tmp_path):
    store = Store(tmp_path / "workflow.sqlite3")
    app = FastAPI()
    install(app)
    app.state.workflow_engine = Engine(store, retrieved)
    # Tests inject a trusted identity provider. Client X-User-ID is never consulted.
    current_actor = ["owner-a"]
    app.state.workflow_identity_provider = lambda request: current_actor[0]
    with TestClient(app) as client:
        result = client.post("/api/workflow/projects", json={"name":"test", "approval_policy":"OWNER_ONLY", "environment":ENV})
        assert result.status_code == 201, result.text
        project = result.json()
        CURRENT_PROJECT[0] = project["id"]
        yield client, app, current_actor, project


def action(setup, name, data=None, expected=None, key=None):
    client, _, _, project = setup
    url = f'/api/workflow/projects/{project["id"]}'
    current = client.get(url).json()
    return client.post(url + "/actions/" + name, json={"expected_version": expected or current["version"], "request_id": key or uuid4().hex, "data":data or {}})


def prepare(setup):
    assert action(setup,"finding", FINDING).status_code == 200
    assert action(setup,"retrieve").status_code == 200
    assert action(setup,"proposal", PROPOSAL).status_code == 200
    return action(setup,"actual", {"code":AFTER, "code_version":"fix-v1", "change_summary":"실제 변경", "claimed_status":"COMPLETED"}).json()


def evidence(hash_value=None, version="fix-v1", filename="../evidence\r\n<script>.txt"):
    return {"target_hash":hash_value or code_hash(AFTER), "target_version":version, "performed_at":"2026-01-01T01:00:00+09:00",
            "performed_by":"신고된 검사자", "tool":"수동 검사", "tool_version":"rule-v1", "result":"PASSED", "summary":"사용자 주장", "filename":filename,
            "content_base64":base64.b64encode(b"untrusted evidence").decode()}


def checks(setup):
    response = action(setup,"inspect")
    assert response.status_code == 200, response.text
    return {r["id"]:r for r in response.json()["state"]["inspections"][-1]["items"]}


def test_cross_project_read_write_download_source_and_approval(setup):
    client, _, actor, project = setup
    prepare(setup)
    data = action(setup,"retest", evidence()).json()
    artifact = data["state"]["retests"][-1]["artifact_id"]
    actor[0] = "owner-b"
    root = f'/api/workflow/projects/{project["id"]}'
    for path in (root, root+"/sources/known", root+"/sources/known/pdf", root+"/artifacts/"+artifact):
        assert client.get(path, headers={"X-User-ID":"owner-a"}).status_code == 403
    for name in ("environment", "approve", "report", "retest"):
        response = client.post(root+"/actions/"+name, json={"expected_version":data["version"], "request_id":uuid4().hex, "data":{}})
        assert response.status_code == 403
    assert client.get("/api/workflow/projects").json() == []


def test_persistence_and_safe_versioned_report(setup):
    client, app, _, project = setup
    prepare(setup)
    action(setup,"proposal", {**PROPOSAL,"unknowns":"```\n<img src=x onerror=alert(1)>\n````"})
    exported = action(setup,"report").json()
    report = exported["state"]["reports"][-1]
    assert report["target_version"] == exported["version"]-1
    assert report["incomplete_count"] > 0
    url = f'/api/workflow/projects/{project["id"]}/artifacts/{report["id"]}'
    downloaded = client.get(url)
    assert downloaded.status_code == 200
    assert '"target_version": '+str(report["target_version"]) in downloaded.text
    assert "미확인" in downloaded.text and "USER_PROVIDED" not in downloaded.text
    assert "`````\n" in downloaded.text
    app.state.workflow_engine = Engine(Store(app.state.workflow_engine.store.path), retrieved)
    reloaded = client.get(f'/api/workflow/projects/{project["id"]}').json()
    assert reloaded["version"] == exported["version"]
    assert reloaded["history"] == exported["history"]
    assert reloaded["state"]["reports"] == exported["state"]["reports"]


def test_parallel_stale_requests_only_one_approval(setup):
    client, _, _, project = setup
    version = prepare(setup)["version"]
    def approve(_):
        return client.post(f'/api/workflow/projects/{project["id"]}/actions/approve', json={"expected_version":version, "request_id":uuid4().hex, "data":{"note":"concurrent"}}).status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(approve, range(2))) == [200,409]


def test_payload_security_and_no_client_actor(setup):
    client, _, _, project = setup
    assert action(setup,"approve", {"note":"x","approver_id":"other"}).status_code == 422
    assert action(setup,"actual", {"code":" ", "code_version":"v1", "change_summary":"x"}).status_code == 422
    response = client.post(f'/api/workflow/projects/{project["id"]}/actions/inspect', json={"expected_version":project["version"],"request_id":uuid4().hex,"data":{}}, headers={"Origin":"https://attacker.invalid"})
    assert response.status_code == 403
    assert client.post("/api/workflow/projects", content=b"x"*1600001, headers={"Content-Type":"application/json"}).status_code == 413
    action(setup,"finding", FINDING)
    action(setup,"retrieve")
    assert client.get(f'/api/workflow/projects/{project["id"]}/sources/known/pdf').status_code == 404
    assert action(setup,"retest", evidence(filename="ok")|{"content_base64":"not base64"}).status_code == 422


def test_auth_bridge_is_fail_closed(tmp_path, monkeypatch):
    monkeypatch.delenv("WORKFLOW_LOCAL_AUTH", raising=False)
    app = FastAPI()
    install(app)
    with TestClient(app) as client:
        assert client.get("/api/workflow/projects", headers={"X-User-ID":"forged"}).json()["code"] == "AUTH_BRIDGE_NOT_CONFIGURED"


def test_local_auth_cannot_be_used_through_proxy_or_external_host(monkeypatch):
    monkeypatch.setenv("WORKFLOW_LOCAL_AUTH","1")
    monkeypatch.setenv("WORKFLOW_DEV_USER","local-owner")
    app=FastAPI();install(app)
    with TestClient(app) as client:
        for headers in ({"Host":"external.invalid"},{"X-Forwarded-For":"127.0.0.1"}):
            assert client.get("/api/workflow/projects",headers=headers).status_code==403



def test_main_registers_workflow_without_changing_existing_health(monkeypatch):
    from backend.main import app
    monkeypatch.delenv("WORKFLOW_LOCAL_AUTH", raising=False)
    with TestClient(app) as client:
        assert client.get("/health").json() == {"status": "ok"}
        response = client.get("/api/workflow/projects", headers={"X-User-ID": "forged"})
        assert response.status_code == 503
        assert response.json()["code"] == "AUTH_BRIDGE_NOT_CONFIGURED"
        assert response.headers["cache-control"] == "no-store"


def test_missing_conditions_and_no_fake_model(setup, monkeypatch):
    assert action(setup,"environment", {}).status_code == 200
    response = action(setup,"finding", FINDING).json()
    assert len(response["questions"]) == 8
    response=action(setup,"generate")
    assert response.json()["code"] == "PROJECT_CONDITIONS_REQUIRED"
    assert len(response.json()["questions"]) == 8
    assert checks(setup)["environment"]["status"] == "보완 필요"
    action(setup,"environment", ENV)
    monkeypatch.delenv("WORKFLOW_LLM_ENABLED", raising=False)
    assert action(setup,"generate").json()["code"] == "MODEL_NOT_CONFIGURED"



def test_citation_membership_and_semantics_are_separate(setup):
    action(setup,"finding", FINDING)
    action(setup,"retrieve")
    assert action(setup,"proposal", {**PROPOSAL, "citation_ids":["invented"]}).status_code == 422
    action(setup,"proposal", PROPOSAL)
    assert checks(setup)["semantic"]["status"] == "미확인"
    action(setup,"citation_review", {"citation_id":"known", "supports_claim":True, "rationale":"원문과 해당 주장을 검토함"})
    result = checks(setup)
    assert result["semantic"]["status"] == "확인 완료"
    assert result["sources"]["status"] == "미확인"  # No fabricated edition.
    assert action(setup,"citation_review", {"citation_id":"invented", "supports_claim":True, "rationale":"bad"}).status_code == 422



def test_missing_and_user_provided_evidence_not_passed(setup):
    prepare(setup)
    assert checks(setup)["completed"]["status"] == "보완 필요"
    result = action(setup,"retest", evidence()).json()
    assert result["state"]["retests"][-1]["provenance"] == "USER_PROVIDED_UNVERIFIED"
    assert result["state"]["retests"][-1]["registered_by"] == "owner-a"
    items = checks(setup)
    assert items["provenance"]["status"] == "미확인"
    assert items["completed"]["status"] == "미확인"
    assert items["retest_target"]["status"] == "확인 완료"
    assert not result["state"]["inspections"][-1]["ready"]



def test_mismatch_and_old_results_after_code_change(setup):
    prepare(setup)
    action(setup,"retest", evidence(version="old-v0"))
    assert checks(setup)["retest_target"]["status"] == "보완 필요"
    action(setup,"retest", evidence(hash_value="0"*64))
    assert checks(setup)["retest_target"]["status"] == "보완 필요"
    action(setup,"retest", evidence())
    action(setup,"actual", {"code":AFTER+"\n<!-- changed -->", "code_version":"fix-v2", "change_summary":"new"})
    assert checks(setup)["retest_target"]["status"] == "보완 필요"



def test_approval_invalidation_stale_and_idempotency(setup):
    current = prepare(setup)
    version, key = current["version"], uuid4().hex
    first = action(setup,"approve", {"note":"검토한 초안 승인"}, expected=version, key=key)
    assert first.status_code == 200 and first.json()["approval_current"]
    repeated = action(setup,"approve", {"note":"검토한 초안 승인"}, expected=version, key=key)
    assert len(repeated.json()["state"]["approvals"]) == 1
    assert action(setup,"approve", {"note":"다른 요청"}, expected=version, key=key).status_code == 409
    changed = action(setup,"environment", {**ENV,"constraints":"변경됨"}).json()
    assert not changed["approval_current"] and len(changed["state"]["approvals"]) == 1
    assert action(setup,"approve", {"note":"오래된 화면"}, expected=version).json()["code"] == "STALE_VERSION"
    assert checks(setup)["approval"]["status"] == "보완 필요"



def test_unknown_binding_context_questions_and_private_source_filter(setup):
    action(setup,"finding", {**FINDING,"binding_context":"UNKNOWN","parameter_type":""})
    current = action(setup,"environment", ENV).json()
    assert len(current["questions"]) == 2
    assert action(setup,"generate").json()["code"] == "PROJECT_CONDITIONS_REQUIRED"
    from backend.workflow.sources import search_sources
    assert search_sources("test", "different-project", retrieved)["sources"] == []



def test_model_returned_invented_citation_is_rejected_without_saving(setup, monkeypatch):
    import backend.workflow.engine as module
    action(setup,"finding",FINDING);action(setup,"retrieve")
    monkeypatch.setattr(module,"model_ready",lambda:True)
    monkeypatch.setenv("WORKFLOW_LLM_MODEL","unit-test-model")
    monkeypatch.setattr(module.llm,"complete",lambda *args,**kwargs:{"text":json.dumps(PROPOSAL|{"citation_ids":["invented"]}),"model":"unit-test-model"})
    response=action(setup,"generate")
    assert response.status_code==422 and response.json()["code"]=="CITATION_NOT_IN_RETRIEVAL"
    client,_,_,project=setup
    assert client.get(f'/api/workflow/projects/{project["id"]}').json()["state"]["proposal"] is None



def test_model_errors_do_not_return_raw_code_or_source(setup, monkeypatch):
    import backend.workflow.engine as module
    action(setup,"finding",FINDING);action(setup,"retrieve")
    monkeypatch.setattr(module,"model_ready",lambda:True)
    monkeypatch.setenv("WORKFLOW_LLM_MODEL","unit-test-model")
    def fail(*args,**kwargs):raise RuntimeError(BEFORE)
    monkeypatch.setattr(module.llm,"complete",fail)
    response=action(setup,"generate")
    assert response.status_code==502 and response.json()=={"code":"MODEL_CALL_FAILED"}



def test_additive_local_migration_preserves_existing_data(tmp_path):
    import sqlite3
    path=tmp_path/"existing.sqlite3"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE existing_records (value TEXT)")
        db.execute("INSERT INTO existing_records VALUES ('keep-me')")
    assert Store(path).list("owner")==[]
    assert Store(path).list("owner")==[]
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT value FROM existing_records").fetchone()[0]=="keep-me"
        assert db.execute("SELECT count(*) FROM wf_schema").fetchone()[0]==1
