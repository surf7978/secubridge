CREATE TABLE g1_workflow.wf_graph_operations (
  project_id TEXT NOT NULL REFERENCES g1_workflow.wf_projects(id),
  actor_id TEXT NOT NULL,
  request_id TEXT NOT NULL,
  request_hash TEXT NOT NULL,
  action TEXT NOT NULL CHECK (action IN ('generate', 'approve', 'reject')),
  input_version INTEGER NOT NULL,
  execution_id TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('STARTED', 'COMPLETE', 'STALE')),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY(project_id, actor_id, request_id)
);
CREATE UNIQUE INDEX wf_graph_pending_operation_idx
  ON g1_workflow.wf_graph_operations(project_id, input_version, action)
  WHERE status='STARTED';
ALTER TABLE g1_workflow.wf_graph_operations ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON g1_workflow.wf_graph_operations FROM PUBLIC;
CREATE TABLE g1_workflow.wf_bridge_tokens (
  token_id TEXT PRIMARY KEY CHECK (length(token_id) BETWEEN 16 AND 100),
  expires_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX wf_bridge_tokens_expiry_idx ON g1_workflow.wf_bridge_tokens(expires_at);
ALTER TABLE g1_workflow.wf_bridge_tokens ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON g1_workflow.wf_bridge_tokens FROM PUBLIC;
