-- Explicit project policy; existing owner-only records retain their policy.
ALTER TABLE g1_workflow.wf_projects DROP CONSTRAINT wf_projects_policy_check;
ALTER TABLE g1_workflow.wf_projects ADD CONSTRAINT wf_projects_policy_check
  CHECK (policy IN ('OWNER_ONLY', 'TEAM_REVIEW'));
