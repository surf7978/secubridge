CREATE TABLE IF NOT EXISTS wf_schema (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS wf_projects (
 id TEXT PRIMARY KEY, owner_id TEXT NOT NULL, name TEXT NOT NULL,
 version INTEGER NOT NULL, policy TEXT NOT NULL CHECK(policy='OWNER_ONLY')
);
CREATE TABLE IF NOT EXISTS wf_versions (
 project_id TEXT NOT NULL REFERENCES wf_projects(id), version INTEGER NOT NULL,
 payload TEXT NOT NULL, snapshot_hash TEXT NOT NULL, actor_id TEXT NOT NULL,
 action TEXT NOT NULL, created_at TEXT NOT NULL, PRIMARY KEY(project_id,version)
);
CREATE TABLE IF NOT EXISTS wf_artifacts (
 id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES wf_projects(id),
 filename TEXT NOT NULL, sha256 TEXT NOT NULL, content BLOB NOT NULL,
 actor_id TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS wf_requests (
 project_id TEXT NOT NULL REFERENCES wf_projects(id), actor_id TEXT NOT NULL,
 request_id TEXT NOT NULL, request_hash TEXT NOT NULL, response TEXT NOT NULL,
 PRIMARY KEY(project_id,actor_id,request_id)
);
