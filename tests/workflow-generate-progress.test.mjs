import { test } from "node:test";
import assert from "node:assert/strict";
import {
  describeProgress,
  startGenerateProgress,
} from "../frontend/ui/workflow/workflow-generate-progress.mjs";

test("progress lines show stage, candidate titles and requirement counts only", () => {
  assert.deepEqual(describeProgress({ stage: "queued" }, 0), [
    "요청 접수 · 0초 경과",
  ]);
  const lines = describeProgress(
    {
      stage: "multi_agent",
      candidates: [
        { document_title: "<b>가이드</b>", page_start: 3, page_end: 4 },
        { document_title: null, page_start: null, page_end: null },
      ],
      evidence: { sufficient: false, supported: 1, partial: 2, unsupported: 0 },
    },
    9,
  );
  assert.equal(lines[0], "기준 근거 확인·조치 재점검 중 · 9초 경과");
  assert.equal(lines[1], "채택 근거 2건: <b>가이드</b> (3–4쪽), 문서명 없음");
  assert.match(lines[2], /지원 1 · 부분 2 · 미지원 0 · 근거가 부족/);
});

test("polling uses the generate request id and stops with elapsed time", async () => {
  const painted = [];
  const target = {
    hidden: true,
    replaceChildren: (...nodes) => painted.push(nodes.map((n) => n.textContent)),
  };
  globalThis.document = {
    createElement: () => ({ textContent: "" }),
  };
  const calls = [];
  let clock = 0;
  let timerFn = null;
  let cleared = false;
  const stop = startGenerateProgress({
    api: async (path) => {
      calls.push(path);
      return { stage: "grading", candidates: [{ document_title: "문서" }], evidence: null };
    },
    projectId: "p 1",
    requestId: "req-12345678",
    target,
    now: () => clock,
    setTimer: (fn) => {
      timerFn = fn;
      return 7;
    },
    clearTimer: (id) => {
      cleared = id === 7;
    },
  });
  assert.equal(target.hidden, false);
  await new Promise((r) => setTimeout(r, 0));
  assert.equal(
    calls[0],
    "/projects/p%201/actions/generate/progress?request_id=req-12345678",
  );
  assert.deepEqual(painted.at(-1), ["근거 채점 중 · 0초 경과", "근거 후보 1건: 문서"]);
  clock = 12_400;
  stop("ok");
  assert.equal(cleared, true);
  assert.equal(painted.at(-1)[0], "응답 저장됨 · 12초");
  await timerFn();
  assert.equal(calls.length, 1);
  delete globalThis.document;
});
