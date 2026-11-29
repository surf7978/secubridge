"""Durable handoff from versioned workflow records to the existing LangGraph API."""
import json
from uuid import uuid4

from backend.auth import AuthenticatedPrincipal
from backend.contracts import ApprovalRequest, RemediationRequest, Scope
from backend.graph.checkpointing import project_checkpoint_config
from backend.services.llm import DEMO_MODE
from . import models
from .readiness import approved
from .sources import questions
from .store import WorkflowError, content_hash, digest, now


def _runtime(request):
    if DEMO_MODE or getattr(request.app.state, 'graph', None) is None:
        raise WorkflowError(503, 'LANGGRAPH_BRIDGE_NOT_CONFIGURED')


def _input(state, project_id):
    finding = state.get('finding')
    if not finding:
        raise WorkflowError(422, 'FINDING_REQUIRED')
    pending = questions(state['environment'], finding)
    if pending:
        raise WorkflowError(422, 'PROJECT_CONDITIONS_REQUIRED', {'questions': pending})
    text = json.dumps({'title': finding['title'], 'description': finding['description'],
                       'environment': state['environment']}, ensure_ascii=False)
    try:
        return RemediationRequest(project_id=project_id, task='fix_plan', finding_text=text,
                                  code_snippet=finding['before_code'], code_analysis_required=True)
    except ValueError:
        raise WorkflowError(422, 'GRAPH_INPUT_SIZE_LIMIT') from None


def _require_review(store, project, actor):
    policy = project['policy']
    if policy == 'OWNER_ONLY':
        if project['owner_id'] != actor:
            raise WorkflowError(403, 'PROJECT_ACCESS_DENIED')
        return
    if policy != 'TEAM_REVIEW':
        raise WorkflowError(403, 'PROJECT_ACCESS_DENIED')
    if not store._is_team_member(actor):
        raise WorkflowError(403, 'GCP_TEAM_MEMBERSHIP_REQUIRED')


def _previous_decision(state):
    draft = state.get('graph_draft') or {}
    return next((decision for decision in state.get('graph_decisions', [])
                 if decision['execution_id'] == draft.get('execution_id')), None)


def _review_input(state, action, data, *, allow_revision=False):
    try:
        note = models.Approval.model_validate(data).note
    except ValueError:
        raise WorkflowError(422, 'INVALID_ACTION_FIELDS') from None
    draft = state.get('graph_draft')
    if not draft or not draft.get('draft_id'):
        raise WorkflowError(409, 'GRAPH_DRAFT_REQUIRED')
    if (draft['environment_hash'] != digest(state['environment']) or
            draft['finding_hash'] != digest(state['finding'])):
        raise WorkflowError(409, 'GRAPH_DRAFT_STALE')
    if not state.get('proposal'):
        raise WorkflowError(422, 'PROPOSAL_REQUIRED')
    previous = _previous_decision(state)
    if previous and not (allow_revision and action == 'approve' and previous['decision'] == 'approved'
                         and not approved(state)):
        raise WorkflowError(409, 'GRAPH_DECISION_ALREADY_RECORDED')
    return note, draft


def _decision_record(project, actor, draft, state, note, decision):
    return {'execution_id': draft['execution_id'], 'draft_id': draft['draft_id'], 'reviewer': actor,
            'decision': decision, 'approved_at': now(), 'target_version': project['version'],
            'content_hash': content_hash(state), 'policy': project['policy'], 'note': note}


def _approve_revision(db, store, project, actor, body, state, draft, note, request_hash):
    record = _decision_record(project, actor, draft, state, note, 'approved')
    record['review_scope'] = 'WORKSPACE_REVISION'
    state['approvals'].append(record)
    version = project['version'] + 1
    db.execute('UPDATE wf_projects SET version=? WHERE id=?', (version, project['id']))
    store._snapshot(db, project['id'], version, state, actor, 'approve')
    db.execute(
        'INSERT INTO wf_graph_operations(project_id,actor_id,request_id,request_hash,action,input_version,execution_id,status) '
        "VALUES (?,?,?,?,'approve',?,?,'COMPLETE')",
        (project['id'], actor, body.request_id, request_hash, body.expected_version, draft['execution_id']),
    )


def _call(request, action, actor, project_id, execution_id, state, data):
    # Reuse the exact existing graph entry points and review checks.
    from backend.main import start_remediation, _resume_locked
    principal = AuthenticatedPrincipal(user_id=actor, project_ids=frozenset([project_id]),
                                       roles=frozenset(['project_reviewer']))
    if action == 'generate':
        request.state.execution_id = execution_id
        # 업무 화면은 항상 SQL 삽입 조치(fix_plan)라 업무 분류 모델을 다시 부르지 않는다.
        request.state.workflow_task_locked = True
        return start_remediation(_input(state, project_id), request, principal)
    _note, draft = _review_input(state, action, data)
    scope = Scope(user_id=actor, project_id=project_id)
    config = project_checkpoint_config(scope, execution_id)
    # Share the original approval lock with the public remediation endpoint.
    with request.app.state.execution_lock('approval:' + config['configurable']['thread_id']) as acquired:
        if not acquired:
            raise WorkflowError(409, 'APPROVAL_IN_PROGRESS')
        snapshot = request.app.state.graph.get_state(config)
        if snapshot.values.get('status') in ('approved', 'rejected'):
            raise WorkflowError(409, 'GRAPH_DECISION_ALREADY_RECORDED')
        return _resume_locked(request.app.state.graph, config, scope, execution_id,
                              ApprovalRequest(project_id=project_id, draft_id=draft['draft_id'],
                                              approved=action == 'approve'), principal)


def _recover(request, action, project_id, actor, execution_id):
    from backend.main import _response
    graph = request.app.state.graph
    snapshot = graph.get_state(project_checkpoint_config(Scope(user_id=actor, project_id=project_id), execution_id))
    if not snapshot.values:
        raise WorkflowError(409, 'GRAPH_OUTCOME_UNKNOWN')
    try:
        stored_scope = Scope.model_validate(snapshot.values.get('scope'))
    except ValueError:
        raise WorkflowError(409, 'GRAPH_OUTCOME_UNKNOWN') from None
    if stored_scope.project_id != project_id:
        raise WorkflowError(409, 'GRAPH_OUTCOME_UNKNOWN')
    if action == 'generate' and stored_scope.user_id != actor:
        raise WorkflowError(409, 'GRAPH_OUTCOME_UNKNOWN')
    interrupted = any(getattr(task, 'interrupts', ()) for task in (snapshot.tasks or ()))
    status = snapshot.values.get('status')
    if action == 'generate' and not interrupted and status != 'no_result':
        raise WorkflowError(409, 'GRAPH_OUTCOME_UNKNOWN')
    if action in ('approve', 'reject') and status != ('approved' if action == 'approve' else 'rejected'):
        raise WorkflowError(409, 'GRAPH_OUTCOME_UNKNOWN')
    if action in ('approve', 'reject') and snapshot.values.get('approval_reviewer_id') != actor:
        raise WorkflowError(409, 'GRAPH_OUTCOME_UNKNOWN')
    return _response(snapshot.values, execution_id=execution_id, mode='live', interrupted=interrupted)


def _set_operation_status(store, project_id, actor, request_id, status, code=None):
    with store.connection(True) as db:
        db.execute(
            'UPDATE wf_graph_operations SET status=?,last_failure_code=?, '
            "recovery_required_at=CASE WHEN ?='RECOVERY_REQUIRED' THEN COALESCE(recovery_required_at,now()) ELSE NULL END "
            "WHERE project_id=? AND actor_id=? AND request_id=? AND status IN ('STARTED','RECOVERY_REQUIRED')",
            (status, code, status, project_id, actor, request_id),
        )


def _mark_call_started(store, project_id, actor, request_id):
    with store.connection(True) as db:
        changed = db.execute(
            "UPDATE wf_graph_operations SET status='STARTED',graph_call_started_at=now(), "
            'last_failure_code=NULL,recovery_required_at=NULL '
            "WHERE project_id=? AND actor_id=? AND request_id=? "
            "AND status IN ('STARTED','FAILED_RETRYABLE') AND graph_call_started_at IS NULL",
            (project_id, actor, request_id),
        )
        if changed.rowcount != 1:
            raise WorkflowError(409, 'GRAPH_OUTCOME_UNKNOWN')


def _mark_recovery_required(store, project_id, actor, request_id, code='GRAPH_OUTCOME_UNKNOWN'):
    try:
        _set_operation_status(store, project_id, actor, request_id, 'RECOVERY_REQUIRED', code)
    except Exception:
        # The committed call-start marker still lets a later request recognize
        # that replay is unsafe if the store is temporarily unavailable here.
        pass


def _mark_retryable(store, project_id, actor, request_id, code='GRAPH_CALL_NOT_STARTED'):
    try:
        with store.connection(True) as db:
            db.execute(
                "UPDATE wf_graph_operations SET status='FAILED_RETRYABLE',last_failure_code=?,recovery_required_at=NULL "
                'WHERE project_id=? AND actor_id=? AND request_id=? AND status IN (\'STARTED\',\'FAILED_RETRYABLE\') '
                'AND graph_call_started_at IS NULL',
                (code, project_id, actor, request_id),
            )
    except Exception:
        # A later request can safely classify a STARTED row with no call-start
        # marker even if this best-effort update could not reach PostgreSQL.
        pass


def _commit_result(store, service, project_id, actor, action, body, execution_id, response):
    result = response.model_dump(mode='json')
    stale = False
    unknown = False
    complete = False
    with store.connection(True) as db:
        project = db.execute('SELECT * FROM wf_projects WHERE id=? FOR UPDATE', (project_id,)).fetchone()
        if not project:
            raise WorkflowError(403, 'PROJECT_ACCESS_DENIED')
        if action == 'generate':
            if project['owner_id'] != actor:
                raise WorkflowError(403, 'PROJECT_ACCESS_DENIED')
        else:
            _require_review(store, project, actor)
        operation = db.execute(
            'SELECT status,graph_call_started_at FROM wf_graph_operations WHERE project_id=? AND actor_id=? AND request_id=?',
            (project_id, actor, body.request_id),
        ).fetchone()
        if operation and operation['status'] == 'COMPLETE':
            complete = True
        elif project['version'] != body.expected_version:
            if operation and operation['graph_call_started_at'] is not None:
                db.execute(
                    "UPDATE wf_graph_operations SET status='RECOVERY_REQUIRED', "
                    "recovery_required_at=COALESCE(recovery_required_at,now()),last_failure_code='STALE_VERSION_AFTER_GRAPH_CALL' "
                    'WHERE project_id=? AND actor_id=? AND request_id=?',
                    (project_id, actor, body.request_id),
                )
                unknown = True
            else:
                db.execute(
                    "UPDATE wf_graph_operations SET status='STALE' WHERE project_id=? AND actor_id=? AND request_id=?",
                    (project_id, actor, body.request_id),
                )
                stale = True
        else:
            state = store._read(db, project_id, actor)['state']
            if action != 'generate':
                note, draft = _review_input(state, action, body.data)
            if action == 'generate':
                if result['status'] not in ('pending_approval', 'no_result'):
                    raise WorkflowError(502, 'GRAPH_RESULT_INVALID')
                state['graph_result'] = result
                state['graph_draft'] = ({'execution_id': execution_id, 'draft_id': result['draft_id'],
                    'claims': result['claims'], 'retrieval_hash': result['retrieval_hash'],
                    'environment_hash': digest(state['environment']), 'finding_hash': digest(state['finding'])}
                    if result['status'] == 'pending_approval' and result['draft_id'] else None)
            else:
                expected = 'approved' if action == 'approve' else 'rejected'
                if result['status'] != expected:
                    raise WorkflowError(502, 'GRAPH_RESULT_INVALID')
                if action == 'approve':
                    recorded = db.execute('SELECT 1 FROM public.remediation_approval_history WHERE project_id=? AND draft_id=? AND reviewer_id=? AND approved=TRUE',
                                          (project_id, draft['draft_id'], actor)).fetchone()
                    if not recorded:
                        raise WorkflowError(409, 'GRAPH_OUTCOME_UNKNOWN')
                record = _decision_record(project, actor, draft, state, note, expected)
                state.setdefault('graph_decisions', []).append(record)
                if action == 'approve':
                    state['approvals'].append(record)
            version = project['version'] + 1
            db.execute('UPDATE wf_projects SET version=? WHERE id=?', (version, project_id))
            store._snapshot(db, project_id, version, state, actor, action)
            updated = db.execute(
                "UPDATE wf_graph_operations SET status='COMPLETE',recovery_required_at=NULL,last_failure_code=NULL "
                "WHERE project_id=? AND actor_id=? AND request_id=? AND status IN ('STARTED','RECOVERY_REQUIRED')",
                (project_id, actor, body.request_id),
            )
            if updated.rowcount != 1:
                raise WorkflowError(409, 'GRAPH_OUTCOME_UNKNOWN')
    if complete:
        return service.view(project_id, actor)
    if unknown:
        raise WorkflowError(409, 'GRAPH_OUTCOME_UNKNOWN')
    if stale:
        raise WorkflowError(409, 'STALE_VERSION')
    return service.view(project_id, actor)


def execute(request, service, project_id, actor, action, body):
    if action not in ('generate', 'approve', 'reject'):
        raise WorkflowError(404, 'ACTION_NOT_FOUND')
    _runtime(request)
    store = service.store
    request_hash = digest({'action': action, **body.model_dump()})
    with request.app.state.execution_lock('g1-graph:' + project_id) as acquired:
        if not acquired:
            raise WorkflowError(409, 'GRAPH_OPERATION_IN_PROGRESS')
        blocked = False
        complete = False
        abandoned = False
        mode = 'call'
        saved = None
        with store.connection(True) as db:
            project = db.execute('SELECT * FROM wf_projects WHERE id=? FOR UPDATE', (project_id,)).fetchone()
            if not project:
                raise WorkflowError(403, 'PROJECT_ACCESS_DENIED')
            if action == 'generate':
                if project['owner_id'] != actor:
                    raise WorkflowError(403, 'PROJECT_ACCESS_DENIED')
            else:
                _require_review(store, project, actor)
            saved = db.execute('SELECT * FROM wf_graph_operations WHERE project_id=? AND actor_id=? AND request_id=?',
                               (project_id, actor, body.request_id)).fetchone()
            if not saved and db.execute('SELECT 1 FROM wf_requests WHERE project_id=? AND actor_id=? AND request_id=?',
                                        (project_id, actor, body.request_id)).fetchone():
                raise WorkflowError(409, 'IDEMPOTENCY_KEY_REUSED')
            if saved and saved['request_hash'] != request_hash:
                raise WorkflowError(409, 'IDEMPOTENCY_KEY_REUSED')
            if saved and saved['status'] == 'COMPLETE':
                complete = True
            elif saved and saved['status'] == 'STALE':
                raise WorkflowError(409, 'STALE_VERSION')
            elif saved and saved['status'] == 'ABANDONED':
                abandoned = True
            else:
                pending = db.execute(
                    "SELECT actor_id,request_id,status,graph_call_started_at FROM wf_graph_operations "
                    "WHERE project_id=? AND status IN ('STARTED','RECOVERY_REQUIRED') "
                    'AND NOT (actor_id=? AND request_id=?) ORDER BY created_at LIMIT 1',
                    (project_id, actor, body.request_id),
                ).fetchone()
                if pending:
                    if pending['status'] == 'STARTED' and pending['graph_call_started_at'] is None:
                        db.execute(
                            "UPDATE wf_graph_operations SET status='FAILED_RETRYABLE',last_failure_code='GRAPH_CALL_NOT_STARTED' "
                            'WHERE project_id=? AND actor_id=? AND request_id=? AND status=\'STARTED\' AND graph_call_started_at IS NULL',
                            (project_id, pending['actor_id'], pending['request_id']),
                        )
                    else:
                        if pending['status'] == 'STARTED':
                            db.execute(
                                "UPDATE wf_graph_operations SET status='RECOVERY_REQUIRED', "
                                "recovery_required_at=COALESCE(recovery_required_at,now()),last_failure_code='GRAPH_OUTCOME_UNKNOWN' "
                                "WHERE project_id=? AND actor_id=? AND request_id=? AND status='STARTED'",
                                (project_id, pending['actor_id'], pending['request_id']),
                            )
                        blocked = True
            if not complete and not abandoned and not blocked:
                if project['version'] != body.expected_version:
                    raise WorkflowError(409, 'STALE_VERSION')
                state = store._read(db, project_id, actor)['state']
                if action == 'generate':
                    if body.data:
                        raise WorkflowError(422, 'UNEXPECTED_FIELDS')
                    _input(state, project_id)
                    execution_id = saved['execution_id'] if saved else uuid4().hex
                else:
                    revision = action == 'approve' and not saved and _previous_decision(state) is not None
                    note, draft = _review_input(state, action, body.data, allow_revision=revision)
                    execution_id = draft['execution_id']
                    if revision:
                        _approve_revision(db, store, project, actor, body, state, draft, note, request_hash)
                        complete = True
                if saved and (saved['status'] == 'RECOVERY_REQUIRED' or (
                        saved['status'] == 'STARTED' and saved['graph_call_started_at'] is not None)):
                    mode = 'recover'
                elif saved and saved['status'] not in ('FAILED_RETRYABLE', 'STARTED'):
                    raise WorkflowError(409, 'GRAPH_OUTCOME_UNKNOWN')
                if not saved and not complete:
                    db.execute(
                        'INSERT INTO wf_graph_operations(project_id,actor_id,request_id,request_hash,action,input_version,execution_id,status) '
                        'VALUES (?,?,?,?,?,?,?,\'STARTED\')',
                        (project_id, actor, body.request_id, request_hash, action, body.expected_version, execution_id),
                    )
        if complete:
            return service.view(project_id, actor)
        if abandoned:
            raise WorkflowError(409, 'GRAPH_OPERATION_ABANDONED')
        if blocked:
            raise WorkflowError(409, 'GRAPH_OUTCOME_UNKNOWN')

        if mode == 'recover':
            try:
                result = _recover(request, action, project_id, actor, execution_id)
            except Exception:
                _mark_recovery_required(store, project_id, actor, body.request_id)
                raise WorkflowError(409, 'GRAPH_OUTCOME_UNKNOWN') from None
        else:
            try:
                _mark_call_started(store, project_id, actor, body.request_id)
            except Exception:
                _mark_retryable(store, project_id, actor, body.request_id)
                raise
            try:
                result = _call(request, action, actor, project_id, execution_id, state, body.data)
            except Exception:
                try:
                    result = _recover(request, action, project_id, actor, execution_id)
                except Exception:
                    _mark_recovery_required(store, project_id, actor, body.request_id)
                    raise WorkflowError(409, 'GRAPH_OUTCOME_UNKNOWN') from None

        try:
            return _commit_result(store, service, project_id, actor, action, body, execution_id, result)
        except WorkflowError as first_error:
            if first_error.code == 'STALE_VERSION':
                raise
            try:
                recovered = _recover(request, action, project_id, actor, execution_id)
                return _commit_result(store, service, project_id, actor, action, body, execution_id, recovered)
            except Exception:
                _mark_recovery_required(store, project_id, actor, body.request_id, first_error.code)
                if first_error.code == 'GRAPH_RESULT_INVALID':
                    raise first_error
                raise WorkflowError(409, 'GRAPH_OUTCOME_UNKNOWN') from None
        except Exception:
            try:
                recovered = _recover(request, action, project_id, actor, execution_id)
                return _commit_result(store, service, project_id, actor, action, body, execution_id, recovered)
            except Exception:
                _mark_recovery_required(store, project_id, actor, body.request_id, 'GRAPH_COMMIT_FAILED')
                raise WorkflowError(409, 'GRAPH_OUTCOME_UNKNOWN') from None
