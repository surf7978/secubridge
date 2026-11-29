-- Apply after the g1_workflow schema exists; never expose the mapping to clients.
CREATE TABLE g1_workflow.wf_google_links (
  site_subject TEXT PRIMARY KEY CHECK (length(site_subject) BETWEEN 1 AND 128),
  google_subject TEXT NOT NULL UNIQUE CHECK (length(google_subject) BETWEEN 1 AND 255),
  google_email TEXT NOT NULL CHECK (length(google_email) BETWEEN 3 AND 254),
  linked_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  verified_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER TABLE g1_workflow.wf_google_links ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON g1_workflow.wf_google_links FROM PUBLIC;
