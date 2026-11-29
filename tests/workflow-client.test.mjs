import { test } from "node:test";
import assert from "node:assert/strict";
import { createWorkflowClient } from "../frontend/ui/workflow/workflow-client.mjs";

test("real requests use same-origin credentials and JSON writes", async () => {
  const calls = [];
  const api = createWorkflowClient({
    fetchImpl: async (url, options) => {
      calls.push({ url, options });
      return { ok: true, json: async () => ({ version: 2 }) };
    },
  });
  assert.deepEqual(await api("/projects"), { version: 2 });
  await api("/projects/p/actions/actual", {
    expected_version: 1,
    request_id: "fixture-1",
    data: { code: "<script>untrusted</script>" },
  });
  assert.equal(calls[0].url, "/api/workflow/projects");
  assert.equal(calls[0].options.credentials, "same-origin");
  assert.equal(calls[0].options.method, undefined);
  assert.equal(calls[1].options.method, "POST");
  assert.equal(calls[1].options.headers["Content-Type"], "application/json");
  assert.equal(
    JSON.parse(calls[1].options.body).data.code,
    "<script>untrusted</script>",
  );
});

test("server version rejection remains an error, without exposing detail content", async () => {
  const api = createWorkflowClient({
    fetchImpl: async () => ({
      ok: false,
      status: 409,
      json: async () => ({ code: "STALE_VERSION", detail: "PRIVATE_DOCUMENT" }),
    }),
  });
  await assert.rejects(
    api("/projects/p", {}),
    (error) =>
      error.code === "STALE_VERSION" &&
      !error.message.includes("PRIVATE_DOCUMENT"),
  );
});

test("invalid JSON is not treated as a successful save", async () => {
  const api = createWorkflowClient({
    fetchImpl: async () => ({
      ok: true,
      json: async () => {
        throw Error("PRIVATE_RESPONSE");
      },
    }),
  });
  await assert.rejects(
    api("/projects"),
    (error) => !error.message.includes("PRIVATE_RESPONSE"),
  );
});

test("unconnected LangGraph is presented as an error, not a successful approval", async () => {
  const api = createWorkflowClient({
    fetchImpl: async () => ({ ok: false, status: 503,
      json: async () => ({ code: "LANGGRAPH_BRIDGE_NOT_CONFIGURED" }) }),
  });
  await assert.rejects(api("/projects/p/actions/approve", {}), error =>
    error.code === "LANGGRAPH_BRIDGE_NOT_CONFIGURED" && /연결을 준비 중/.test(error.message));
});

test("ambiguous and abandoned graph operations explain the recovery path", async () => {
  for (const [code, phrase] of [
    ["GRAPH_OUTCOME_UNKNOWN", "운영자 복구"],
    ["GRAPH_OPERATION_ABANDONED", "새 요청"],
  ]) {
    const api = createWorkflowClient({
      fetchImpl: async () => ({
        ok: false,
        status: 409,
        json: async () => ({ code }),
      }),
    });
    await assert.rejects(api("/projects/p/actions/generate", {}), error =>
      error.code === code && error.message.includes(phrase));
  }
});

test("showcase returns clones and never calls the business API", async () => {
  const source = {
    id: "synthetic",
    name: "Read only",
    version: 1,
    state: { finding: null },
  };
  const api = createWorkflowClient({
    showcase: true,
    showcaseData: source,
    fetchImpl: () => assert.fail("unexpected business request"),
  });
  const project = await api("/projects/synthetic");
  project.state.finding = "local modification";
  assert.equal(source.state.finding, null);
  assert.deepEqual(await api("/projects"), [
    { id: "synthetic", name: "Read only", version: 1 },
  ]);
  await assert.rejects(
    api("/projects/synthetic/actions/approve", {}),
    /미리보기/,
  );
});
