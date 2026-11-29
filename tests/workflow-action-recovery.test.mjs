import { test } from "node:test";
import assert from "node:assert/strict";
import { createWorkflowActionRecovery } from "../frontend/ui/workflow/workflow-action-recovery.mjs";

function memoryStorage() {
  const values = new Map();
  return {
    getItem: (key) => values.get(key) ?? null,
    setItem: (key, value) => values.set(key, value),
    removeItem: (key) => values.delete(key),
  };
}

test("ambiguous graph action can be retried with the exact request after reload", () => {
  const storage = memoryStorage();
  const firstTab = createWorkflowActionRecovery(storage);
  const request = {
    expected_version: 4,
    request_id: "request_12345678",
    data: { note: "reviewed" },
  };
  firstTab.save("project-a", "approve", request);

  const reloadedTab = createWorkflowActionRecovery(storage);
  assert.deepEqual(reloadedTab.get("project-a"), { action: "approve", request });
  reloadedTab.clear("project-a", "different-request");
  assert.deepEqual(reloadedTab.get("project-a"), { action: "approve", request });
  reloadedTab.clear("project-a", request.request_id);
  assert.equal(reloadedTab.get("project-a"), null);
});

test("only bounded graph actions are retained in session recovery storage", () => {
  const recovery = createWorkflowActionRecovery(memoryStorage());
  const request = { expected_version: 1, request_id: "request_12345678", data: {} };
  recovery.save("project-a", "retest", request);
  assert.equal(recovery.get("project-a"), null);
  recovery.save("project-b", "generate", { ...request, data: { note: "x".repeat(20000) } });
  assert.equal(recovery.get("project-b"), null);
});
