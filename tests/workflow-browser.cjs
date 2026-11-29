// Run with NODE_PATH=<repo>/tmp/browser-qa/node_modules. No deployed service used.
const { chromium } = require("playwright");
const fs = require("node:fs/promises");
const assert = require("node:assert/strict");
const path = require("node:path");
const baseUrl = process.env.WORKFLOW_TEST_BASE_URL || "http://127.0.0.1:8767";
(async () => {
  await fs.mkdir("output/workflow-verification", { recursive: true });
  const browser = await chromium.launch({
    executablePath:
      process.env.CHROME_PATH ||
      "C:/Program Files/Google/Chrome/Application/chrome.exe",
    headless: true,
    downloadsPath: path.resolve("tmp/browser-downloads"),
  });
  const page = await browser.newPage({
    viewport: { width: 1440, height: 1000 },
  });
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto(baseUrl + "/demo");
  await page
    .getByRole("button", { name: "조치 작업 공간", exact: true })
    .click();
  await page.locator(".wf-new-project > summary").click();
  await page.locator("#wf-project-name").fill("브라우저 검증 프로젝트");
  await page
    .getByRole("button", { name: "프로젝트 만들기", exact: true })
    .click();
  await page.locator("#wf-status").filter({ hasText: "업무 v1" }).waitFor();
  const save = async (key, values) => {
    const group = {
      environment: 0,
      finding: 0,
      proposal: 1,
      actual: 2,
      retest: 2,
      approval: 3,
    }[key];
    await page.locator("#wf-tab-" + group).click();
    const f = page.locator(`form[data-key="${key}"]`);
    for (const [k, v] of Object.entries(values)) {
      const control = f.locator(`[name="${k}"]`);
      if (await control.evaluate((n) => n.tagName === "SELECT"))
        await control.selectOption(v);
      else await control.fill(v);
    }
    const response = page.waitForResponse(
      (r) => r.url().includes("/actions/") && r.request().method() === "POST",
    );
    await page.locator(`[data-quick-save="${key}"]`).click();
    const r = await response;
    assert.equal(r.status(), 200, await r.text());
    await page.waitForFunction(
      () =>
        !document
          .querySelector("#wf-project-name")
          .closest("section")
          .querySelector("button").disabled,
    );
  };
  await save("environment", {
    Java: "17",
    Spring: "5.3",
    eGovFrame: "4.2",
    MyBatis: "3.5",
    security_requirements: "입력값과 SQL 구문 분리",
    constraints: "라이브러리 추가 금지",
    standard_document: "프로젝트 적용 기준",
    standard_edition: "2026-10",
  });
  const before =
    '<select>SELECT * FROM users WHERE name = ${name}</select>\n<!-- <img src=x onerror="window.workflowXss=1"> -->';
  const after = "<select>SELECT * FROM users WHERE name = #{name}</select>";
  await save("finding", {
    title: "MyBatis SQL 삽입",
    description: "값 바인딩 위치의 문자열 치환",
    code_version: "before-v1",
    before_code: before,
    binding_context: "VALUE",
    parameter_type: "String",
  });
  await page.locator("#wf-tab-1").click();
  const searchResponse = page.waitForResponse((r) =>
    r.url().endsWith("/actions/retrieve"),
  );
  await page
    .getByRole("button", { name: "현재 지적사항의 근거 검색", exact: true })
    .click();
  assert.equal((await searchResponse).status(), 200);
  await page.locator(".wf-source").first().waitFor();
  assert.ok((await page.locator(".wf-source").count()) > 0);
  const citation = page
    .locator('form[data-key="proposal"] fieldset input')
    .first();
  await citation.check();
  await save("proposal", {
    reason: "입력값 바인딩으로 변경 검토",
    conditions: "값 매개변수 위치에 한정, 버전 호환성 검토 필요",
    after_code: after,
    application_reason: "원문을 담당자가 검토할 예정",
    retest_items: "정상 조회와 구문 입력, 오류 처리 확인",
    unknowns: "원문 판본과 호환성 확인 전",
  });
  await save("actual", {
    code_version: "fix-v1",
    change_summary: "담당자가 적용한 수정 코드 등록",
    code: after,
  });
  assert.equal(await page.evaluate(() => window.workflowXss), undefined);
  const actualHash = await page.locator("#wf-actual-meta").textContent();
  assert.match(actualHash, /[a-f0-9]{64}/);
  await page.locator("#wf-evidence").setInputFiles({
    name: "evidence.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("사용자 제출 증빙. 자동 검사 아님."),
  });
  await save("retest", {
    performed_at: "2026-01-01T01:00:00+09:00",
    performed_by: "사용자 신고 검사자",
    tool: "수동 점검",
    tool_version: "rule-v1",
    summary: "실행 결과 미검증",
  });
  await save("approval", {
    note: "현재 초안 검토. 미확인 항목은 제출 전 보완 필요",
  });
  assert.match(
    await page.locator("#wf-approval .wf-meta").textContent(),
    /현재 내용 승인됨/,
  );
  await page.locator('[data-view="reports"]').click();
  const inspectResponse = page.waitForResponse((r) =>
    r.url().endsWith("/actions/inspect"),
  );
  await page.locator("#wf-inspect-report").click();
  assert.equal((await inspectResponse).status(), 200);
  await page.locator("#wf-report-results .wf-result").first().waitFor();
  await page.locator('[data-report-filter="미확인"]').click();
  assert.ok(
    (await page.locator('#wf-report-results [data-status="미확인"]').count()) >
      0,
  );
  const reportResponse = page.waitForResponse((r) =>
    r.url().endsWith("/actions/report"),
  );
  const downloadEvent = page.waitForEvent("download");
  await page.locator("#wf-export-report").click();
  const exported = await (await reportResponse).json();
  assert.ok(exported.state.reports[0].incomplete_count > 0);
  const download = await downloadEvent;
  await download.saveAs("output/workflow-verification/remediation-draft.md");
  const reportText = await fs.readFile(
    "output/workflow-verification/remediation-draft.md",
    "utf8",
  );
  assert.ok(reportText.includes("USER_PROVIDED_UNVERIFIED"));
  assert.ok(
    reportText.includes(
      '"target_version": ' + exported.state.reports[0].target_version,
    ),
  );
  await page.locator("#wf-open-workspace").click();
  await page.reload();
  await page.locator('[data-view="workflow"]').click();
  await page
    .locator(".wf-project-heading h2")
    .filter({ hasText: "브라우저 검증 프로젝트" })
    .waitFor();
  assert.equal(
    await page.locator('form[data-key="actual"] [name="code"]').inputValue(),
    after,
  );
  const historyCount = await page.locator("#wf-history .wf-timeline > li").count();
  assert.ok(historyCount >= 9);
  await page.screenshot({
    path: "output/workflow-verification/workspace-light.png",
    fullPage: true,
  });
  await page.evaluate(() => {
    document.documentElement.dataset.theme = "dark";
  });
  await page.screenshot({
    path: "output/workflow-verification/workspace-dark.png",
    fullPage: true,
  });
  await page.setViewportSize({ width: 390, height: 844 });
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth > innerWidth,
  );
  assert.equal(overflow, false);
  await page.screenshot({
    path: "output/workflow-verification/workspace-mobile.png",
    fullPage: true,
  });
  await save("actual", {
    code_version: "fix-v2",
    code: after + "\n<!-- changed -->",
    change_summary: "승인 후 변경 검증",
  });
  assert.match(
    await page.locator("#wf-approval .wf-meta").textContent(),
    /재승인 필요/,
  );
  assert.deepEqual(errors, []);
  await fs.writeFile(
    "output/workflow-verification/browser.json",
    JSON.stringify(
      {
        passed: true,
        engine: "Chrome / Playwright",
        historyCount,
        viewportChecks: [1440, 390],
        realCorpus: true,
        automaticRetest: false,
        modelGeneration: false,
        pageErrors: errors,
      },
      null,
      2,
    ),
  );
  await browser.close();
  console.log(
    "Browser workflow passed: real corpus, persistence, draft, approval invalidation, mobile, no page errors.",
  );
})().catch((e) => {
  console.error(e);
  process.exit(1);
});
