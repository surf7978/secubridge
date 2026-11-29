"""PostgreSQL workflow store. Schema migrations are applied separately."""
from contextlib import contextmanager
import json

import psycopg
from psycopg.rows import dict_row

from .store import Store, WorkflowError, digest


class _Connection:
    """Existing workflow engine uses positional SQLite-style placeholders."""
    def __init__(self, connection):
        self.connection = connection

    def execute(self, sql, params=()):
        return self.connection.execute(sql.replace("?", "%s"), params)


class PostgresStore(Store):
    supports_team_review = True

    def __init__(self, database_url, membership=None):
        if not database_url:
            raise WorkflowError(503, "WORKFLOW_STORE_UNAVAILABLE")
        self._database_url = database_url
        self._membership = membership

    @contextmanager
    def connection(self, write=False):
        # No DDL or migration on requests. A missing schema fails closed.
        try:
            with psycopg.connect(self._database_url, row_factory=dict_row, connect_timeout=8) as conn:
                conn.execute("SET LOCAL search_path TO g1_workflow, pg_catalog")
                yield _Connection(conn)
        except psycopg.Error:
            raise WorkflowError(503, "WORKFLOW_STORE_UNAVAILABLE") from None

    def list(self, actor):
        member = self._is_team_member(actor)
        with self.connection() as db:
            return [dict(r) for r in db.execute(
                "SELECT p.id,p.name,p.version FROM wf_projects p "
                "JOIN wf_versions v ON v.project_id=p.id AND v.version=1 "
                "WHERE p.owner_id=? OR (p.policy='TEAM_REVIEW' AND ?) "
                "ORDER BY v.created_at DESC,p.id DESC", (actor, member))]

    def _is_team_member(self, actor):
        if self._membership is None:
            return False
        with self.connection() as db:
            link = db.execute('SELECT google_email FROM wf_google_links WHERE site_subject=?', (actor,)).fetchone()
        if not link:
            return False
        from backend.services.gcp_iam_membership import MembershipUnavailable
        try:
            return self._membership.is_direct_member(link['google_email'])
        except MembershipUnavailable:
            raise WorkflowError(503, 'GCP_MEMBERSHIP_UNAVAILABLE') from None

    def _read(self, db, project_id, actor):
        project = db.execute('SELECT * FROM wf_projects WHERE id=?', (project_id,)).fetchone()
        if not project or (project['owner_id'] != actor and
                (project['policy'] != 'TEAM_REVIEW' or not self._is_team_member(actor))):
            raise WorkflowError(403, 'PROJECT_ACCESS_DENIED')
        row = db.execute('SELECT * FROM wf_versions WHERE project_id=? AND version=?',
                         (project_id, project['version'])).fetchone()
        return {'id':project_id, 'name':project['name'], 'version':project['version'],
                'policy':project['policy'], 'state':json.loads(row['payload']),
                'snapshot_hash':row['snapshot_hash'], 'created_at':row['created_at']}

    def link_google(self, actor, google_subject, google_email):
        with self.connection(True) as db:
            row = db.execute(
                "INSERT INTO wf_google_links(site_subject, google_subject, google_email) VALUES (?,?,?) "
                "ON CONFLICT (site_subject) DO UPDATE SET google_email=excluded.google_email, verified_at=now() "
                "WHERE wf_google_links.google_subject=excluded.google_subject RETURNING site_subject",
                (actor, google_subject, google_email)).fetchone()
            if not row:
                raise WorkflowError(409, 'GOOGLE_LINK_CONFLICT')

    def consume_workflow_token(self, token_id, expiry):
        with self.connection(True) as db:
            db.execute('DELETE FROM wf_bridge_tokens WHERE expires_at < now()')
            row = db.execute(
                'INSERT INTO wf_bridge_tokens(token_id, expires_at) VALUES (?,to_timestamp(?)) '
                'ON CONFLICT (token_id) DO NOTHING RETURNING token_id',
                (token_id, expiry),
            ).fetchone()
            return row is not None

    def mutate(self, project_id, actor, action, request, transform):
        request_hash = digest({"action": action, **request.model_dump()})
        blocked = False
        response = None
        with self.connection(True) as db:
            # Match graph_bridge's session advisory lock while graph work runs
            # outside a PostgreSQL row transaction.
            db.execute("SELECT pg_advisory_xact_lock(hashtextextended(?, 0))", ("g1-graph:" + project_id,))
            # Lock the project before reading version and idempotency state.
            locked = db.execute("SELECT owner_id,policy FROM wf_projects WHERE id=? FOR UPDATE", (project_id,)).fetchone()
            if not locked or (locked["owner_id"] != actor and not (
                    action in ('approve', 'reject') and locked['policy'] == 'TEAM_REVIEW' and self._is_team_member(actor))):
                raise WorkflowError(403, "PROJECT_ACCESS_DENIED")
            current = self._read(db, project_id, actor)
            if db.execute('SELECT 1 FROM wf_graph_operations WHERE project_id=? AND actor_id=? AND request_id=?',
                          (project_id, actor, request.request_id)).fetchone():
                raise WorkflowError(409, 'IDEMPOTENCY_KEY_REUSED')
            pending = db.execute(
                "SELECT actor_id,request_id,status,graph_call_started_at FROM wf_graph_operations "
                "WHERE project_id=? AND status IN ('STARTED','RECOVERY_REQUIRED') ORDER BY created_at LIMIT 1",
                (project_id,),
            ).fetchone()
            if pending:
                if pending['status'] == 'STARTED' and pending['graph_call_started_at'] is None:
                    db.execute(
                        "UPDATE wf_graph_operations SET status='FAILED_RETRYABLE',last_failure_code='GRAPH_CALL_NOT_STARTED' "
                        "WHERE project_id=? AND actor_id=? AND request_id=? AND status='STARTED' AND graph_call_started_at IS NULL",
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
            if not blocked:
                saved = db.execute("SELECT * FROM wf_requests WHERE project_id=? AND actor_id=? AND request_id=?",
                                   (project_id, actor, request.request_id)).fetchone()
                if saved:
                    if saved["request_hash"] != request_hash:
                        raise WorkflowError(409, "IDEMPOTENCY_KEY_REUSED")
                    response = json.loads(saved["response"])
                else:
                    if current["version"] != request.expected_version:
                        raise WorkflowError(409, "STALE_VERSION")
                    transform(current["state"], current["version"], db)
                    version = current["version"] + 1
                    changed = db.execute("UPDATE wf_projects SET version=? WHERE id=? AND version=?",
                                         (version, project_id, current["version"]))
                    if changed.rowcount != 1:
                        raise WorkflowError(409, "STALE_VERSION")
                    self._snapshot(db, project_id, version, current["state"], actor, action)
                    response = self._read(db, project_id, actor)
                    db.execute("INSERT INTO wf_requests VALUES (?,?,?,?,?)",
                               (project_id, actor, request.request_id, request_hash, json.dumps(response, ensure_ascii=False)))
        if blocked:
            raise WorkflowError(409, 'GRAPH_OUTCOME_UNKNOWN')
        return response
