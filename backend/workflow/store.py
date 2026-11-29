"""Local, additive SQLite store. Immutable snapshots and optimistic concurrency."""
from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from uuid import uuid4


def now():
    return datetime.now(timezone.utc).isoformat()


def digest(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def code_hash(code):
    return sha256(code.encode("utf-8")).hexdigest()


def content_hash(state):
    content = {k: state.get(k) for k in ("environment", "finding", "proposal", "actual", "retests", "retrieval", "citation_reviews")}
    if state.get('graph_draft') is not None:
        content['graph_draft'] = state['graph_draft']
    return digest(content)


class WorkflowError(Exception):
    def __init__(self, status, code, details=None):
        self.status, self.code = status, code
        self.details = details or {}


class Store:
    supports_team_review = False
    def __init__(self, path):
        self.path = Path(path)

    @contextmanager
    def connection(self, write=False):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            db.executescript((Path(__file__).parent / "migrations/001_workflow.sql").read_text(encoding="utf-8"))
            db.execute("INSERT OR IGNORE INTO wf_schema VALUES (1,?)", (now(),))
            db.commit()
            if write:
                db.execute("BEGIN IMMEDIATE")
            yield db
            if write:
                db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def _read(self, db, project_id, actor):
        project = db.execute("SELECT * FROM wf_projects WHERE id=?", (project_id,)).fetchone()
        if not project or project["owner_id"] != actor:
            raise WorkflowError(403, "PROJECT_ACCESS_DENIED")
        row = db.execute("SELECT * FROM wf_versions WHERE project_id=? AND version=?", (project_id, project["version"])).fetchone()
        return {"id": project_id, "name": project["name"], "version": project["version"], "policy": project["policy"],
                "state": json.loads(row["payload"]), "snapshot_hash": row["snapshot_hash"], "created_at": row["created_at"]}

    def create(self, actor, model):
        if model.approval_policy == 'TEAM_REVIEW' and not self.supports_team_review:
            raise WorkflowError(503, 'TEAM_REVIEW_REQUIRES_POSTGRES')
        project_id = uuid4().hex
        state = {"environment": model.environment.model_dump(), "finding": None, "proposal": None,
                 "actual": None, "retrieval": None, "retests": [], "citation_reviews": [], "approvals": [], "inspections": []}
        with self.connection(True) as db:
            db.execute("INSERT INTO wf_projects VALUES (?,?,?,?,?)", (project_id, actor, model.name, 1, model.approval_policy))
            self._snapshot(db, project_id, 1, state, actor, "create")
            return self._read(db, project_id, actor)

    def _snapshot(self, db, project_id, version, state, actor, action):
        db.execute("INSERT INTO wf_versions VALUES (?,?,?,?,?,?,?)", (project_id, version,
                   json.dumps(state, ensure_ascii=False), digest(state), actor, action, now()))

    def read(self, project_id, actor):
        with self.connection() as db:
            result = self._read(db, project_id, actor)
            result["history"] = [dict(r) for r in db.execute(
                "SELECT version,snapshot_hash,actor_id,action,created_at FROM wf_versions WHERE project_id=? ORDER BY version", (project_id,))]
            return result

    def list(self, actor):
        with self.connection() as db:
            return [dict(r) for r in db.execute("SELECT id,name,version FROM wf_projects WHERE owner_id=? ORDER BY rowid DESC", (actor,))]

    def mutate(self, project_id, actor, action, request, transform):
        request_hash = digest({"action": action, **request.model_dump()})
        with self.connection(True) as db:
            current = self._read(db, project_id, actor)
            saved = db.execute("SELECT * FROM wf_requests WHERE project_id=? AND actor_id=? AND request_id=?", (project_id, actor, request.request_id)).fetchone()
            if saved:
                if saved["request_hash"] != request_hash:
                    raise WorkflowError(409, "IDEMPOTENCY_KEY_REUSED")
                return json.loads(saved["response"])
            if current["version"] != request.expected_version:
                raise WorkflowError(409, "STALE_VERSION")
            transform(current["state"], current["version"], db)
            version = current["version"] + 1
            changed = db.execute("UPDATE wf_projects SET version=? WHERE id=? AND version=?", (version, project_id, current["version"]))
            if changed.rowcount != 1:
                raise WorkflowError(409, "STALE_VERSION")
            self._snapshot(db, project_id, version, current["state"], actor, action)
            response = self._read(db, project_id, actor)
            db.execute("INSERT INTO wf_requests VALUES (?,?,?,?,?)", (project_id, actor, request.request_id, request_hash, json.dumps(response, ensure_ascii=False)))
            return response

    def artifact(self, project_id, artifact_id, actor):
        with self.connection() as db:
            self._read(db, project_id, actor)
            row = db.execute("SELECT * FROM wf_artifacts WHERE project_id=? AND id=?", (project_id, artifact_id)).fetchone()
            if not row:
                raise WorkflowError(404, "ARTIFACT_NOT_FOUND")
            return dict(row)
