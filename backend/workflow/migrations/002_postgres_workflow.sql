-- Apply explicitly after review. This private schema is not exposed through the Data API.
CREATE SCHEMA IF NOT EXISTS g1_workflow;
REVOKE ALL ON SCHEMA g1_workflow FROM PUBLIC;
CREATE TABLE IF NOT EXISTS g1_workflow.wf_projects (
 id TEXT PRIMARY KEY, owner_id TEXT NOT NULL, name TEXT NOT NULL,
 version INTEGER NOT NULL, policy TEXT NOT NULL CHECK(policy = 'OWNER_ONLY')
);
CREATE INDEX IF NOT EXISTS wf_projects_owner_idx ON g1_workflow.wf_projects(owner_id);
CREATE TABLE IF NOT EXISTS g1_workflow.wf_versions (
 project_id TEXT NOT NULL REFERENCES g1_workflow.wf_projects(id), version INTEGER NOT NULL,
 payload TEXT NOT NULL, snapshot_hash TEXT NOT NULL, actor_id TEXT NOT NULL,
 action TEXT NOT NULL, created_at TEXT NOT NULL, PRIMARY KEY(project_id, version)
);
CREATE TABLE IF NOT EXISTS g1_workflow.wf_artifacts (
 id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES g1_workflow.wf_projects(id),
 filename TEXT NOT NULL, sha256 TEXT NOT NULL, content BYTEA NOT NULL,
 actor_id TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS g1_workflow.wf_requests (
 project_id TEXT NOT NULL REFERENCES g1_workflow.wf_projects(id), actor_id TEXT NOT NULL,
 request_id TEXT NOT NULL, request_hash TEXT NOT NULL, response TEXT NOT NULL,
 PRIMARY KEY(project_id, actor_id, request_id)
);
ALTER TABLE g1_workflow.wf_projects ENABLE ROW LEVEL SECURITY;
ALTER TABLE g1_workflow.wf_versions ENABLE ROW LEVEL SECURITY;
ALTER TABLE g1_workflow.wf_artifacts ENABLE ROW LEVEL SECURITY;
ALTER TABLE g1_workflow.wf_requests ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON ALL TABLES IN SCHEMA g1_workflow FROM PUBLIC;
