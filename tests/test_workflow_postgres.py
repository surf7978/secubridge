"""Integration checks require an explicitly selected local disposable database."""
import os
import base64
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import psycopg
import pytest
import jwt
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.workflow.models import ActionRequest, ProjectCreate
from backend.workflow.engine import Engine
from backend.workflow.api import install
from backend.workflow.bridge import AUDIENCE, ISSUER, workflow_bridge_identity
from backend.workflow.postgres_store import PostgresStore
from backend.workflow.recovery import resolve_operation
from backend.workflow.store import WorkflowError, code_hash

LEGACY_ACTOR = 'g1-legacy-started-migration'
LEGACY_REQUEST_ID = 'legacy-started-request'


@pytest.fixture(scope="module")
def database_url():
    url = os.getenv("G1_TEST_DATABASE_URL", "")
    if not url:
        pytest.skip("set G1_TEST_DATABASE_URL for isolated PostgreSQL integration checks")
    target = urlsplit(url)
    if target.hostname not in ("127.0.0.1", "localhost", "::1") or target.path != "/g1_test":
        pytest.fail("integration checks require the local disposable g1_test database")
    with psycopg.connect(url) as conn:
        conn.execute(Path('supabase/migrations/20261105015900_g1_workflow_base.sql').read_text(encoding='utf-8'))
        conn.execute(Path('supabase/migrations/20261105020005_g1_google_link.sql').read_text(encoding='utf-8'))
        conn.execute(Path('supabase/migrations/20261105020500_g1_team_review.sql').read_text(encoding='utf-8'))
        conn.execute(Path('supabase/migrations/20261105020836_g1_graph_operations.sql').read_text(encoding='utf-8'))
    legacy = PostgresStore(url).create(LEGACY_ACTOR, ProjectCreate(name='legacy-started', approval_policy='OWNER_ONLY'))
    with psycopg.connect(url) as conn:
        conn.execute(
            "INSERT INTO g1_workflow.wf_graph_operations "
            "(project_id,actor_id,request_id,request_hash,action,input_version,execution_id,status) "
            "VALUES (%s,%s,%s,%s,'generate',1,%s,'STARTED')",
            (legacy['id'], LEGACY_ACTOR, LEGACY_REQUEST_ID, 'c' * 64, 'legacy-started-execution'),
        )
        conn.execute(Path('supabase/migrations/20261106010000_g1_graph_operation_recovery.sql').read_text(encoding='utf-8'))
    return url


def test_migration_quarantines_legacy_started_operation(database_url):
    from backend.workflow.graph_bridge import _mark_call_started
    store = PostgresStore(database_url)
    with psycopg.connect(database_url) as conn:
        operation = conn.execute(
            'SELECT project_id,status,graph_call_started_at,recovery_required_at,last_failure_code '
            'FROM g1_workflow.wf_graph_operations WHERE actor_id=%s AND request_id=%s',
            (LEGACY_ACTOR, LEGACY_REQUEST_ID),
        ).fetchone()
    assert operation[1] == 'RECOVERY_REQUIRED'
    assert operation[2] is None
    assert operation[3] is not None
    assert operation[4] == 'LEGACY_STARTED_OUTCOME_UNKNOWN'
    with pytest.raises(WorkflowError) as blocked:
        store.mutate(operation[0], LEGACY_ACTOR, 'finding', ActionRequest(expected_version=1, request_id=uuid4().hex, data={}),
                     lambda state, _version, _db: state.update(finding={'title': 'must not run'}))
    assert blocked.value.code == 'GRAPH_OUTCOME_UNKNOWN'
    with pytest.raises(WorkflowError) as call_started:
        _mark_call_started(store, operation[0], LEGACY_ACTOR, LEGACY_REQUEST_ID)
    assert call_started.value.code == 'GRAPH_OUTCOME_UNKNOWN'


def test_postgres_persists_and_isolates_users(database_url):
    store = PostgresStore(database_url)
    actor = "g1-test-" + uuid4().hex
    project = store.create(actor, ProjectCreate(name="synthetic", approval_policy="OWNER_ONLY"))
    request = ActionRequest(expected_version=1, request_id=uuid4().hex, data={})
    def change(state, _version, _db):
        state["finding"] = {"title": "synthetic"}
    result = store.mutate(project["id"], actor, "finding", request, change)
    assert result["version"] == 2
    assert store.mutate(project["id"], actor, "finding", request, change) == result
    assert PostgresStore(database_url).read(project["id"], actor)["state"]["finding"]["title"] == "synthetic"
    assert store.list(actor)[0]["id"] == project["id"]
    assert store.list("different-owner") == []
    with pytest.raises(WorkflowError) as denied:
        store.read(project["id"], "different-owner")
    assert denied.value.status == 403


def test_unclaimed_graph_operation_does_not_lock_project(database_url):
    store = PostgresStore(database_url)
    actor = 'g1-recovery-' + uuid4().hex
    project = store.create(actor, ProjectCreate(name='unclaimed', approval_policy='OWNER_ONLY'))
    request_id, execution_id = uuid4().hex, uuid4().hex
    with psycopg.connect(database_url) as conn:
        conn.execute(
            "INSERT INTO g1_workflow.wf_graph_operations "
            "(project_id,actor_id,request_id,request_hash,action,input_version,execution_id,status) "
            "VALUES (%s,%s,%s,%s,'generate',1,%s,'STARTED')",
            (project['id'], actor, request_id, 'a' * 64, execution_id),
        )
    result = store.mutate(project['id'], actor, 'finding',
                          ActionRequest(expected_version=1, request_id=uuid4().hex, data={}),
                          lambda state, _version, _db: state.update(finding={'title':'synthetic'}))
    with psycopg.connect(database_url) as conn:
        status = conn.execute(
            'SELECT status FROM g1_workflow.wf_graph_operations WHERE project_id=%s AND request_id=%s',
            (project['id'], request_id),
        ).fetchone()[0]
    assert result['version'] == 2
    assert status == 'FAILED_RETRYABLE'


def test_started_graph_call_requires_explicit_recovery(database_url):
    store = PostgresStore(database_url)
    actor = 'g1-recovery-' + uuid4().hex
    project = store.create(actor, ProjectCreate(name='started', approval_policy='OWNER_ONLY'))
    request_id, execution_id = uuid4().hex, uuid4().hex
    with psycopg.connect(database_url) as conn:
        conn.execute(
            "INSERT INTO g1_workflow.wf_graph_operations "
            "(project_id,actor_id,request_id,request_hash,action,input_version,execution_id,status,graph_call_started_at) "
            "VALUES (%s,%s,%s,%s,'generate',1,%s,'STARTED',now())",
            (project['id'], actor, request_id, 'b' * 64, execution_id),
        )
    with pytest.raises(WorkflowError) as blocked:
        store.mutate(project['id'], actor, 'finding',
                     ActionRequest(expected_version=1, request_id=uuid4().hex, data={}),
                     lambda state, _version, _db: state.update(finding={'title':'synthetic'}))
    with psycopg.connect(database_url) as conn:
        operation = conn.execute(
            'SELECT status,recovery_required_at FROM g1_workflow.wf_graph_operations WHERE project_id=%s AND request_id=%s',
            (project['id'], request_id),
        ).fetchone()
    assert blocked.value.code == 'GRAPH_OUTCOME_UNKNOWN'
    assert operation[0] == 'RECOVERY_REQUIRED'
    assert operation[1] is not None
    with pytest.raises(ValueError, match='OPERATOR_CONFIRMATION_REQUIRED'):
        resolve_operation(database_url, project_id=project['id'], actor_id=actor, request_id=request_id,
                          resolution='ABANDON', operator_id='test-operator',
                          reason='synthetic outcome reconciled', confirmed=False)
    with psycopg.connect(database_url) as lock_conn:
        lock_conn.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
            ('g1-graph:' + project['id'],),
        )
        with pytest.raises(ValueError, match='GRAPH_OPERATION_IN_PROGRESS'):
            resolve_operation(database_url, project_id=project['id'], actor_id=actor, request_id=request_id,
                              resolution='ABANDON', operator_id='test-operator',
                              reason='synthetic outcome reconciled', confirmed=True)
    resolution = resolve_operation(database_url, project_id=project['id'], actor_id=actor, request_id=request_id,
                                   resolution='ABANDON', operator_id='test-operator',
                                   reason='synthetic graph effects reconciled', confirmed=True)
    assert resolution['status_after'] == 'ABANDONED'
    with psycopg.connect(database_url) as conn:
        status, events = conn.execute(
            'SELECT o.status,count(e.event_id) FROM g1_workflow.wf_graph_operations o '
            'LEFT JOIN g1_workflow.wf_graph_operation_recovery_events e USING (project_id,actor_id,request_id) '
            'WHERE o.project_id=%s AND o.request_id=%s GROUP BY o.status',
            (project['id'], request_id),
        ).fetchone()
    assert status == 'ABANDONED'
    assert events == 1
    result = store.mutate(project['id'], actor, 'finding',
                          ActionRequest(expected_version=1, request_id=uuid4().hex, data={}),
                          lambda state, _version, _db: state.update(finding={'title':'synthetic'}))
    assert result['version'] == 2


def test_google_links_persist_and_do_not_reassign_accounts(database_url):
    store = PostgresStore(database_url)
    actor = 'g1-link-' + uuid4().hex
    google = 'google-' + uuid4().hex
    store.link_google(actor, google, 'member@example.com')
    store.link_google(actor, google, 'updated@example.com')
    with psycopg.connect(database_url) as conn:
        row = conn.execute('SELECT google_subject,google_email FROM g1_workflow.wf_google_links WHERE site_subject=%s', (actor,)).fetchone()
    assert row == (google, 'updated@example.com')
    with pytest.raises(WorkflowError) as error:
        store.link_google(actor, 'different-google', 'other@example.com')
    assert error.value.code == 'GOOGLE_LINK_CONFLICT'


def test_team_can_review_but_cannot_edit_and_revocation_takes_effect(database_url):
    class Membership:
        active = True
        def is_direct_member(self, email):
            assert email == 'team@example.com'
            return self.active
    membership = Membership()
    store = PostgresStore(database_url, membership)
    owner, reviewer = 'owner-' + uuid4().hex, 'reviewer-' + uuid4().hex
    store.link_google(reviewer, 'google-' + uuid4().hex, 'team@example.com')
    team = store.create(owner, ProjectCreate(name='team project', approval_policy='TEAM_REVIEW'))
    private = store.create(owner, ProjectCreate(name='private project', approval_policy='OWNER_ONLY'))
    assert store.read(team['id'], reviewer)['name'] == 'team project'
    assert team['id'] in [p['id'] for p in store.list(reviewer)]
    with pytest.raises(WorkflowError):
        store.read(private['id'], reviewer)
    request = ActionRequest(expected_version=1, request_id=uuid4().hex, data={})
    with pytest.raises(WorkflowError) as denied:
        store.mutate(team['id'], reviewer, 'finding', request, lambda s, v, db: None)
    assert denied.value.code == 'PROJECT_ACCESS_DENIED'
    result = store.mutate(team['id'], reviewer, 'approve', request,
                          lambda s, v, db: s.update(approvals=[{'reviewer':reviewer}]))
    assert result['state']['approvals'][0]['reviewer'] == reviewer
    membership.active = False
    with pytest.raises(WorkflowError):
        store.read(team['id'], reviewer)


def test_graph_draft_and_team_approval_are_bound_to_version(database_url, monkeypatch):
    from contextlib import contextmanager
    from types import SimpleNamespace
    from backend.contracts import RemediationResponse, ClaimResponse
    from backend.workflow import graph_bridge
    class Membership:
        def is_direct_member(self, email): return email == 'reviewer@example.com'
    @contextmanager
    def lock(_key): yield True
    app = SimpleNamespace(state=SimpleNamespace(graph=object(), execution_lock=lock))
    request = SimpleNamespace(app=app, state=SimpleNamespace())
    store = PostgresStore(database_url, Membership())
    engine = Engine(store, require_langgraph=True)
    owner, reviewer = 'owner-' + uuid4().hex, 'reviewer-' + uuid4().hex
    store.link_google(reviewer, 'google-' + uuid4().hex, 'reviewer@example.com')
    environment = {'technologies':{'Java':'17','Spring':'5','eGovFrame':'4','MyBatis':'3'},
                   'security_requirements':'binding', 'constraints':'none', 'standard_document':'guide', 'standard_edition':'1'}
    project = store.create(owner, ProjectCreate.model_validate({'name':'team','approval_policy':'TEAM_REVIEW','environment':environment}))
    finding = {'title':'SQL injection','description':'synthetic input','before_code':'SELECT ${name}',
               'code_version':'v1','binding_context':'VALUE','parameter_type':'String','identifier_policy':'',
               'kind':'JAVA_MYBATIS_SQL_INJECTION'}
    store.mutate(project['id'], owner, 'finding', ActionRequest(expected_version=1, request_id=uuid4().hex, data={}),
                 lambda state, version, db: state.update(finding=finding))
    with psycopg.connect(database_url) as conn:
        conn.execute('CREATE TABLE IF NOT EXISTS public.remediation_approval_history (project_id TEXT,draft_id TEXT,reviewer_id TEXT,approved BOOLEAN)')
    calls = []
    def fake_call(_request, action, actor, project_id, execution_id, state, data):
        calls.append(action)
        if action == 'generate':
            return RemediationResponse(status='pending_approval', execution_id=execution_id, draft_id='draft-123',
                                       claims=[ClaimResponse(text='Use a parameter.', citations=[])], mode='live')
        with psycopg.connect(database_url) as conn:
            conn.execute('INSERT INTO public.remediation_approval_history VALUES (%s,%s,%s,TRUE)',
                         (project_id,'draft-123',actor))
        return RemediationResponse(status='approved', execution_id=execution_id, draft_id='draft-123', mode='live')
    monkeypatch.setattr(graph_bridge, 'DEMO_MODE', False)
    monkeypatch.setattr(graph_bridge, '_call', fake_call)
    generated = ActionRequest(expected_version=2, request_id=uuid4().hex, data={})
    result = graph_bridge.execute(request, engine, project['id'], owner, 'generate', generated)
    assert result['state']['graph_draft']['claims'][0]['text'] == 'Use a parameter.'
    graph_bridge.execute(request, engine, project['id'], owner, 'generate', generated)
    assert calls == ['generate']
    proposal = {'reason':'manual reason','conditions':'conditions','after_code':'#{name}',
                'application_reason':'manual review','retest_items':'manual','unknowns':'', 'citation_ids':[]}
    store.mutate(project['id'], owner, 'proposal', ActionRequest(expected_version=3, request_id=uuid4().hex, data={}),
                 lambda state, version, db: state.update(proposal=proposal))
    approval = ActionRequest(expected_version=4, request_id=uuid4().hex, data={'note':'reviewed'})
    result = graph_bridge.execute(request, engine, project['id'], reviewer, 'approve', approval)
    assert result['approval_current'] is True
    assert result['state']['approvals'][0]['reviewer'] == reviewer

    assert result['state']['approvals'][0]['target_version'] == 4
    store.mutate(project['id'], owner, 'finding', ActionRequest(expected_version=5, request_id=uuid4().hex, data={}),
                 lambda state, version, db: state['finding'].update(description='changed'))
    assert engine.view(project['id'], owner)['approval_current'] is False
    failed = ActionRequest(expected_version=6, request_id=uuid4().hex, data={})
    def interrupted(*args):
        calls.append('interrupted')
        raise OSError('synthetic failure')
    monkeypatch.setattr(graph_bridge, '_call', interrupted)
    with pytest.raises(WorkflowError) as unknown:
        graph_bridge.execute(request, engine, project['id'], owner, 'generate', failed)
    assert unknown.value.code == 'GRAPH_OUTCOME_UNKNOWN'
    with psycopg.connect(database_url) as conn:
        status = conn.execute(
            'SELECT status,graph_call_started_at FROM g1_workflow.wf_graph_operations WHERE project_id=%s AND request_id=%s',
            (project['id'], failed.request_id),
        ).fetchone()
    assert status[0] == 'RECOVERY_REQUIRED'
    assert status[1] is not None
    with pytest.raises(WorkflowError) as blocked:
        store.mutate(project['id'], owner, 'finding', ActionRequest(expected_version=6, request_id=uuid4().hex, data={}),
                     lambda state, version, db: state.update(finding=None))
    assert blocked.value.code == 'GRAPH_OUTCOME_UNKNOWN'
    with pytest.raises(WorkflowError):
        graph_bridge.execute(request, engine, project['id'], owner, 'generate',
                             ActionRequest(expected_version=6, request_id=uuid4().hex, data={}))
    with pytest.raises(WorkflowError) as retry_unknown:
        graph_bridge.execute(request, engine, project['id'], owner, 'generate', failed)
    assert retry_unknown.value.code == 'GRAPH_OUTCOME_UNKNOWN'
    assert calls.count('interrupted') == 1
    def recovered(_request, action, project_id, actor, execution_id):
        return RemediationResponse(status='pending_approval', execution_id=execution_id, draft_id='draft-456',
                                   claims=[ClaimResponse(text='Recovered.', citations=[])], mode='live')
    monkeypatch.setattr(graph_bridge, '_recover', recovered)
    result = graph_bridge.execute(request, engine, project['id'], owner, 'generate', failed)
    assert result['state']['graph_draft']['claims'][0]['text'] == 'Recovered.'
    assert calls.count('interrupted') == 1
    with psycopg.connect(database_url) as conn:
        status = conn.execute(
            'SELECT status FROM g1_workflow.wf_graph_operations WHERE project_id=%s AND request_id=%s',
            (project['id'], failed.request_id),
        ).fetchone()[0]
    assert status == 'COMPLETE'


def test_real_langgraph_adapter_with_offline_agents_and_team_review(database_url, monkeypatch):
    from contextlib import contextmanager
    from hashlib import sha256
    from types import SimpleNamespace
    from langgraph.checkpoint.memory import MemorySaver
    from backend.graph.build import build_graph
    from backend.workflow import graph_bridge
    monkeypatch.setenv('LANGFUSE_ENABLED', '0')
    monkeypatch.setenv('DEEP_AGENT_ENABLED', '0')
    monkeypatch.setenv('MULTI_AGENT_ENABLED', '0')
    monkeypatch.setattr(graph_bridge, 'DEMO_MODE', False)
    class Membership:
        def is_direct_member(self, email): return email == 'team@example.com'
    @contextmanager
    def lock(_key): yield True
    text = 'Use bound SQL parameters.'
    hit = {'chunk_id':'chunk-a','doc_id':'synthetic','source_sha256':'a'*64,'text':text,
           'text_sha256':sha256(text.encode()).hexdigest(),'chunk_sha256':code_hash(text),
           'source_path':'guide.md','section':'binding','page':1,'rank':1,'retrieval_method':'synthetic'}
    draft_id = uuid4().hex
    with psycopg.connect(database_url) as conn:
        conn.execute('CREATE TABLE IF NOT EXISTS public.remediation_approval_history (project_id TEXT,draft_id TEXT,reviewer_id TEXT,approved BOOLEAN)')
    def record(scope, draft, decision):
        with psycopg.connect(database_url) as conn:
            conn.execute('INSERT INTO public.remediation_approval_history VALUES (%s,%s,%s,TRUE)',
                         (scope.project_id,draft.draft_id,decision.reviewer_id))
    graph = build_graph(retriever=lambda q, k: [hit], checkpointer=MemorySaver(),
                        task_router=lambda **kw: {
                            'task': kw['requested_task'], 'reason': 'synthetic explicit task'},
                        evidence_grader=lambda **kw: {'sufficient':True,'reason':'synthetic'},
                        fix_plan_agent=lambda state, **kw: {'draft_id':draft_id,'claims':[{'text':text,'citation_ids':['chunk-a']}]},
                        verifier=lambda **kw: {'valid':True,'reason':'synthetic'}, approval_recorder=record)
    app = SimpleNamespace(state=SimpleNamespace(graph=graph, execution_lock=lock, memory_store=None))
    request = SimpleNamespace(app=app, state=SimpleNamespace())
    store = PostgresStore(database_url, Membership())
    engine = Engine(store, retriever=lambda _q, k: [hit][:k], require_langgraph=True)
    owner, reviewer = 'owner-'+uuid4().hex, 'reviewer-'+uuid4().hex
    store.link_google(reviewer, 'google-'+uuid4().hex, 'team@example.com')
    env={'technologies':{'Java':'17','Spring':'5','eGovFrame':'4','MyBatis':'3'},'security_requirements':'binding',
         'constraints':'none','standard_document':'guide','standard_edition':'1'}
    project=store.create(owner, ProjectCreate.model_validate({'name':'offline','approval_policy':'TEAM_REVIEW','environment':env}))
    finding={'title':'SQL injection','description':'synthetic','before_code':'SELECT ${name}',
             'code_version':'v1','binding_context':'VALUE','parameter_type':'String','identifier_policy':'',
             'kind':'JAVA_MYBATIS_SQL_INJECTION'}
    store.mutate(project['id'],owner,'finding',ActionRequest(expected_version=1,request_id=uuid4().hex,data={}),
                 lambda state, version, db:state.update(finding=finding))
    result=engine.execute(project['id'],owner,'retrieve',ActionRequest(expected_version=2,request_id=uuid4().hex,data={}))
    assert result['state']['retrieval']['sources'][0]['id']=='chunk-a'
    result=graph_bridge.execute(request,engine,project['id'],owner,'generate',
                                ActionRequest(expected_version=3,request_id=uuid4().hex,data={}))
    assert result['state']['graph_draft']['claims'][0]['text'] == text
    assert result['state']['graph_draft']['claims'][0]['citations'][0]['chunk_id'] == 'chunk-a'
    proposal={'reason':'bind SQL values','conditions':'when using value parameters','after_code':'SELECT * FROM users WHERE name = #{name}',
              'citation_ids':['chunk-a'],'application_reason':'separate SQL from user data','retest_items':'confirm bound parameters','unknowns':'query was not executed'}
    result=engine.execute(project['id'],owner,'proposal',ActionRequest(expected_version=4,request_id=uuid4().hex,data=proposal))
    assert result['state']['proposal']['origin']=='HUMAN_ENTERED'
    after='SELECT * FROM users WHERE name = #{name}'
    result=engine.execute(project['id'],owner,'actual',ActionRequest(expected_version=5,request_id=uuid4().hex,data={
        'code':after,'code_version':'v2','change_summary':'synthetic bound parameter change','claimed_status':'IN_PROGRESS'}))
    assert result['state']['actual']['code_hash']==code_hash(after)
    result=engine.execute(project['id'],owner,'retest',ActionRequest(expected_version=6,request_id=uuid4().hex,data={
        'target_version':'v2','target_hash':code_hash(after),'performed_at':datetime.now(timezone.utc).isoformat(),
        'performed_by':'synthetic tester','tool':'manual fixture','tool_version':'1','result':'UNKNOWN',
        'summary':'test was not actually run','filename':'synthetic.txt',
        'content_base64':base64.b64encode(b'synthetic unverified evidence').decode()}))
    assert result['state']['retests'][-1]['verification']=='미확인'
    result=graph_bridge.execute(request,engine,project['id'],reviewer,'approve',
                                ActionRequest(expected_version=7,request_id=uuid4().hex,data={'note':'reviewed'}))
    assert result['approval_current'] is True
    assert result['state']['approvals'][0]['reviewer'] == reviewer
    report=engine.execute(project['id'],owner,'report',ActionRequest(expected_version=8,request_id=uuid4().hex,data={}))
    artifact=store.artifact(project['id'],report['state']['reports'][-1]['id'],owner)
    report_text=bytes(artifact['content']).decode()
    assert '## LangGraph 생성 결과' in report_text and text in report_text
    assert '## 검토·승인 이력' in report_text and reviewer in report_text
    assert '사용자 제공·미검증' in report_text
    assert report['version']==9 and report['approval_current'] is True

    rejected_project=store.create(owner,ProjectCreate.model_validate({'name':'offline reject','approval_policy':'TEAM_REVIEW','environment':env}))
    store.mutate(rejected_project['id'],owner,'finding',ActionRequest(expected_version=1,request_id=uuid4().hex,data={}),
                 lambda state, version, db:state.update(finding=finding))
    graph_bridge.execute(request,engine,rejected_project['id'],owner,'generate',
                         ActionRequest(expected_version=2,request_id=uuid4().hex,data={}))
    store.mutate(rejected_project['id'],owner,'proposal',ActionRequest(expected_version=3,request_id=uuid4().hex,data={}),
                 lambda state, version, db:state.update(proposal={'citation_ids':[]}))
    rejected_action=ActionRequest(expected_version=4,request_id=uuid4().hex,data={'note':'needs changes'})
    snapshot=store._snapshot
    failed_once=False
    def fail_after_graph(db, project_id, version, state, actor, action):
        nonlocal failed_once
        if action=='reject' and not failed_once:
            failed_once=True
            raise RuntimeError('synthetic commit failure')
        return snapshot(db,project_id,version,state,actor,action)
    monkeypatch.setattr(store,'_snapshot',fail_after_graph)
    recovered=graph_bridge.execute(request,engine,rejected_project['id'],reviewer,'reject',rejected_action)
    assert failed_once is True
    assert recovered['version']==5
    assert recovered['state']['graph_decisions'][-1]['decision']=='rejected'
    assert recovered['state']['graph_decisions'][-1]['reviewer']==reviewer
    monkeypatch.setattr(store,'_snapshot',snapshot)
    repeated=graph_bridge.execute(request,engine,rejected_project['id'],reviewer,'reject',rejected_action)
    assert repeated['version']==5
    execution_id = recovered['state']['graph_decisions'][-1]['execution_id']
    assert sum(d['execution_id']==execution_id for d in repeated['state']['graph_decisions'])==1


def test_concurrent_writes_do_not_overwrite_or_duplicate(database_url):
    store = PostgresStore(database_url)
    actor = "g1-test-" + uuid4().hex
    project = store.create(actor, ProjectCreate(name="concurrency", approval_policy="OWNER_ONLY"))
    requests = [ActionRequest(expected_version=1, request_id=uuid4().hex, data={}) for _ in range(2)]
    def submit(request):
        try:
            return store.mutate(project["id"], actor, "finding", request,
                                lambda state, _v, _db: state.update(finding={"title": "synthetic"}))["version"]
        except WorkflowError as exc:
            return exc.code
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(submit, requests))
    assert sorted(map(str, results)) == ["2", "STALE_VERSION"]
    assert store.read(project["id"], actor)["version"] == 2


def test_engine_stores_evidence_and_report(database_url):
    store = PostgresStore(database_url)
    actor = "g1-test-" + uuid4().hex
    project = store.create(actor, ProjectCreate(name="synthetic", approval_policy="OWNER_ONLY"))
    hit = {"chunk_id": "known", "doc_id": "fixture", "source_path": "guide.md",
           "section": "binding", "text": "Synthetic evidence", "chunk_sha256": code_hash("Synthetic evidence")}
    engine = Engine(store, retriever=lambda question, k: [hit])
    def action(name, data):
        version = store.read(project["id"], actor)["version"]
        return engine.execute(project["id"], actor, name,
                              ActionRequest(expected_version=version, request_id=uuid4().hex, data=data))
    before = "SELECT * FROM users WHERE name = ${name}"
    after = "SELECT * FROM users WHERE name = #{name}"
    action("finding", {"title": "SQL injection", "description": "synthetic", "before_code": before,
                       "code_version": "v1", "binding_context": "VALUE", "parameter_type": "String"})
    action("retrieve", {})
    action("proposal", {"reason": "bind values", "conditions": "value position", "after_code": after,
                        "citation_ids": ["known"], "application_reason": "separate SQL and data",
                        "retest_items": "manual check", "unknowns": "not verified"})
    action("actual", {"code": after, "code_version": "v2", "change_summary": "synthetic", "claimed_status": "COMPLETED"})
    result = action("retest", {"target_hash": code_hash(after), "target_version": "v2",
                               "performed_at": "2026-01-01T00:00:00+00:00", "performed_by": "tester",
                               "tool": "manual", "tool_version": "v1", "result": "PASSED",
                               "summary": "user claim", "filename": "sample.txt",
                               "content_base64": base64.b64encode(b"synthetic evidence").decode()})
    artifact_id = result["state"]["retests"][-1]["artifact_id"]
    assert bytes(store.artifact(project["id"], artifact_id, actor)["content"]) == b"synthetic evidence"
    report = action("report", {})["state"]["reports"][-1]
    assert bytes(store.artifact(project["id"], report["id"], actor)["content"])


def test_exposed_role_cannot_read_without_policy(database_url):
    from psycopg import sql
    role = "g1_test_" + uuid4().hex
    with psycopg.connect(database_url) as conn:
        conn.execute(sql.SQL("CREATE ROLE {} NOLOGIN").format(sql.Identifier(role)))
        conn.execute(sql.SQL("GRANT USAGE ON SCHEMA g1_workflow TO {}").format(sql.Identifier(role)))
        conn.execute(sql.SQL("GRANT SELECT ON g1_workflow.wf_projects TO {}").format(sql.Identifier(role)))
        conn.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(role)))
        assert conn.execute("SELECT count(*) FROM g1_workflow.wf_projects").fetchone()[0] == 0


def test_authenticated_workflow_api_uses_postgres_and_blocks_graph_bypass(database_url, monkeypatch):
    secret = 'g1-local-workflow-bridge-test-secret-32-bytes'
    monkeypatch.setenv('WORKFLOW_BRIDGE_SECRET', secret)
    monkeypatch.setenv('AUTH_SECRET', 'g1-local-separate-account-secret-32-bytes')
    app = FastAPI()
    install(app)
    app.state.workflow_identity_provider = workflow_bridge_identity
    app.state.workflow_engine = Engine(PostgresStore(database_url), require_langgraph=True)
    def bearer(subject):
        now = int(time.time())
        token = jwt.encode({'iss': ISSUER, 'aud': AUDIENCE, 'sub': subject,
                            'iat': now, 'exp': now + 30, 'jti': uuid4().hex}, secret, algorithm='HS256')
        return {'Authorization': 'Bearer ' + token}
    owner = 'g1-test-' + uuid4().hex
    with TestClient(app) as client:
        replay_headers = bearer(owner)
        assert client.get('/api/workflow/projects', headers=replay_headers).status_code == 200
        assert client.get('/api/workflow/projects', headers=replay_headers).status_code == 401
        response = client.post('/api/workflow/projects', headers=bearer(owner),
                               json={'name': 'synthetic', 'approval_policy': 'OWNER_ONLY'})
        assert response.status_code == 201, response.text
        project = response.json()
        path = '/api/workflow/projects/' + project['id']
        assert client.get(path, headers=bearer(owner)).status_code == 200
        assert client.get(path, headers=bearer('other-user')).status_code == 403
        for action_name in ('generate', 'approve'):
            response = client.post(path + '/actions/' + action_name, headers=bearer(owner),
                                   json={'expected_version': project['version'], 'request_id': uuid4().hex, 'data': {}})
            assert response.status_code == 503
            assert response.json()['code'] == 'LANGGRAPH_BRIDGE_NOT_CONFIGURED'
        assert client.get(path, headers=bearer(owner)).json()['version'] == project['version']
