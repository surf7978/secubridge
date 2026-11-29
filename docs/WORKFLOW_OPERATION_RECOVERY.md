# Workflow graph operation recovery

Use this procedure only for an operation reported as `RECOVERY_REQUIRED`. It is an internal operator action; the Sites API does not expose a recovery route.

## Before resolving

1. Confirm the target database and operation identifiers from the task report. The command reads `DATABASE_URL` from the environment or the repository `.env`; it never prints the connection string.
2. Run the command without `--apply` first. It prints the operation ID, action, execution ID, status, graph-call start time, and last failure code.
3. Inspect the LangGraph checkpoint for the operation's project/execution ID and, for approval, the matching `remediation_approval_history` row. Do not copy prompt, response, code, or user evidence into the recovery reason.
4. If the checkpoint proves the requested graph action completed, do not resolve it as retry or abandon. Resubmit the original request ID and identical body so the normal `_recover()` path can persist the result.

## Retry an operation confirmed not applied

Choose `retry` only after confirming the graph action did not take effect. The command moves the existing request to `FAILED_RETRYABLE`, clears its graph-call marker, and writes an audit event. The client must retry using the same request ID and identical request body; the existing execution ID is retained.

```powershell
python scripts/recover_workflow_operation.py `
  --project-id <project-id> --actor-id <actor-id> --request-id <request-id> `
  --resolution retry --operator-id <operator-id> `
  --reason "Checkpoint and approval history confirm no graph effect" `
  --confirm-outcome-reviewed --apply
```

For a non-local database, add `--allow-remote` only after independently verifying the selected database. Without `--apply`, the command is read-only.

## Close an operation after reconciling its effects

Choose `abandon` only after completing any required business-side reconciliation and confirming the operation must not be retried. The command moves it to `ABANDONED`, records the operator and reason, and releases the project-wide operation gate. A replay of the same request ID remains rejected.

```powershell
python scripts/recover_workflow_operation.py `
  --project-id <project-id> --actor-id <actor-id> --request-id <request-id> `
  --resolution abandon --operator-id <operator-id> `
  --reason "Approval was reconciled manually; replay is prohibited" `
  --confirm-outcome-reviewed --apply
```

The command refuses to change an operation unless its current status is `RECOVERY_REQUIRED`. Recovery events are stored separately from the current operation row so later resolutions do not erase earlier audit entries.
