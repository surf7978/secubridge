const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const sources = [
  path.join(__dirname, "../frontend/ui/approval/remediation-approval.js"),
  path.join(__dirname, "../frontend/account/public/demo/assets/remediation-approval.js"),
];

class Element {
  constructor(id = "") {
    this.id = id;
    this.children = [];
    this.dataset = {};
    this.handlers = {};
    this.value = "";
    this.hidden = false;
    this.textContent = "";
    this.className = "";
  }
  set innerHTML(_value) {
    throw Error("innerHTML must not be used for server response content");
  }
  append(...nodes) { this.children.push(...nodes); }
  replaceChildren(...nodes) { this.children = nodes; }
  addEventListener(type, handler) { this.handlers[type] = handler; }
  querySelectorAll() { return []; }
  scrollIntoView() {}
}

function boot(source, payload) {
  const ids = [
    "remediation-form", "result", "result-status", "claims", "decision-actions",
    "workflow-diagnostics", "message", "reviewer-token", "project-id", "task",
    "finding", "code", "code-required", "result-meta", "decision-note", "approve",
    "reject", "load-pending", "pending-json",
  ];
  const elements = Object.fromEntries(ids.map((id) => [id, new Element(id)]));
  elements["reviewer-token"].value = "synthetic-token";
  elements["project-id"].value = "synthetic-project";
  elements.task.value = "fix_plan";
  const calls = [];
  const document = {
    getElementById: (id) => elements[id],
    createElement: (tag) => Object.assign(new Element(), { tagName: tag.toUpperCase() }),
  };
  const window = {
    location: { origin: "https://site.test" },
    addEventListener() {},
  };
  vm.runInNewContext(source, {
    document,
    window,
    fetch: async (url) => {
      calls.push(url);
      return { ok: true, json: async () => payload };
    },
  });
  return {
    elements,
    calls,
    submit: () => elements["remediation-form"].handlers.submit({ preventDefault() {} }),
  };
}

function textContent(node) {
  return [node.textContent, ...node.children.map(textContent)].join(" ");
}

for (const sourcePath of sources) {
  test(`${path.basename(path.dirname(sourcePath))}: shows safe Supervisor and G4 diagnostics`, async () => {
    const source = fs.readFileSync(sourcePath, "utf8");
    const page = boot(source, {
      status: "no_result",
      execution_id: "synthetic-execution",
      mode: "live",
      claims: [],
      routing_decision: {
        task: "fix_plan",
        reason: "요청된 태스크 선택 <img src=x onerror=alert(1)>",
      },
      multi_agent_status: "budget_exceeded",
      multi_agent_error_type: "G4_SUBAGENT_BUDGET_EXCEEDED",
      multi_agent_memo: { private: "DO_NOT_RENDER" },
    });
    await page.submit();

    const diagnostics = page.elements["workflow-diagnostics"];
    const rendered = textContent(diagnostics);
    assert.equal(diagnostics.hidden, false);
    assert.match(rendered, /Supervisor 선택/);
    assert.match(rendered, /수정안 검토/);
    assert.match(rendered, /onerror=alert\(1\)/);
    assert.match(rendered, /G4 전문 에이전트/);
    assert.match(rendered, /호출 한도에 도달했습니다/);
    assert.match(rendered, /G4_SUBAGENT_BUDGET_EXCEEDED/);
    assert.doesNotMatch(rendered, /DO_NOT_RENDER/);
    assert.deepEqual(page.calls, [
      sourcePath.includes(`${path.sep}frontend${path.sep}account${path.sep}`)
        ? "/api/remediation/answer"
        : "/v1/remediation/answer",
    ]);
  });

  test(`${path.basename(path.dirname(sourcePath))}: hides demo diagnostics and masks unknown errors`, async () => {
    const source = fs.readFileSync(sourcePath, "utf8");
    const page = boot(source, {
      status: "no_result",
      execution_id: "synthetic-execution",
      mode: "demo",
      claims: [],
      routing_decision: { task: "fix_plan", reason: "synthetic reason" },
      multi_agent_status: "failed",
      multi_agent_error_type: "PRIVATE_EXCEPTION",
    });
    await page.submit();
    const diagnostics = page.elements["workflow-diagnostics"];
    assert.equal(diagnostics.hidden, true);
    assert.doesNotMatch(textContent(diagnostics), /PRIVATE_EXCEPTION|synthetic reason/);
  });

  test(`${path.basename(path.dirname(sourcePath))}: masks unknown live errors and accepts old responses`, async () => {
    const source = fs.readFileSync(sourcePath, "utf8");
    const page = boot(source, {
      status: "no_result",
      execution_id: "synthetic-execution",
      mode: "live",
      claims: [],
      multi_agent_status: "failed",
      multi_agent_error_type: "PRIVATE_EXCEPTION",
    });
    await page.submit();
    let diagnostics = page.elements["workflow-diagnostics"];
    assert.equal(diagnostics.hidden, false);
    assert.match(textContent(diagnostics), /내부 오류 내용은 표시하지 않습니다/);
    assert.doesNotMatch(textContent(diagnostics), /PRIVATE_EXCEPTION/);

    const oldPage = boot(source, {
      status: "no_result",
      execution_id: "old-execution",
      mode: "live",
      claims: [],
    });
    await oldPage.submit();
    diagnostics = oldPage.elements["workflow-diagnostics"];
    assert.equal(diagnostics.hidden, true);
  });
}
