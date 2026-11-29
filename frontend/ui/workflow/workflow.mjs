// User/server values are assigned through textContent/value, never HTML templates.
import { mountWorkspaceNavigation } from "./workflow-navigation.mjs";
import { mountReportReview } from "./report-review.mjs";
import { createWorkflowClient } from "./workflow-client.mjs";
import { createWorkflowActionRecovery } from "./workflow-action-recovery.mjs";
import { buildWorkflowForms } from "./workflow-forms.mjs";
import { startGenerateProgress } from "./workflow-generate-progress.mjs";
import { renderWorkflow } from "./workflow-render.mjs";
const root = document.querySelector("#workflow-content");
const showcase =
  document.querySelector('meta[name="secubridge-workflow-mode"]')?.content ===
  "showcase";
const showcaseData = showcase
  ? (await import("./workflow-showcase.mjs")).project
  : null;
const api = createWorkflowClient({ showcase, showcaseData });
const actionRecovery = createWorkflowActionRecovery();
const reportDownloads = document.createElement("div");
reportDownloads.id = "wf-report-downloads";
reportDownloads.setAttribute("aria-live", "polite");
document.querySelector("#workflow-report-content").append(reportDownloads);
const el = (tag, text, cls) => {
  const n = document.createElement(tag);
  if (text !== undefined) n.textContent = text;
  if (cls) n.className = cls;
  return n;
};
const button = (text, fn, cls = "secondary") => {
  const b = el("button", text, cls);
  b.type = "button";
  b.addEventListener("click", () => safe(fn));
  return b;
};
let project = null,
  busy = false;
let workspaceNav = null;
let reportReview = null;
const shell = el("div", undefined, "wf-shell");
root.append(shell);
const top = el("section", undefined, "wf-top");
const heading = el("div", undefined, "wf-project-heading");
heading.append(el("h2", "업무 프로젝트"), el("p", "프로젝트를 선택하거나 새로 만드세요."));
top.append(heading);
const row = el("div", undefined, "wf-project-row"),
  selectLabel = el("label", "업무 프로젝트"),
  selector = el("select");
selector.id = "wf-project-select";
selectLabel.append(selector);
selectLabel.className = "wf-project-switch";
const nameLabel = el("label", "새 프로젝트 이름"),
  nameInput = el("input");
nameInput.id = "wf-project-name";
nameInput.maxLength = 120;
nameLabel.append(nameInput);
const policyLabel = el("label", "승인 정책"),
  policy = el("select");
policy.append(new Option("생성자만 조회·수정·다운로드·승인", "OWNER_ONLY"));
policy.append(new Option("GCP 팀원 검토·승인", "TEAM_REVIEW"));
policyLabel.append(policy);
const create = button(
  "프로젝트 만들기",
  async () => {
    if (!nameInput.value.trim()) throw Error("프로젝트 이름을 입력하세요.");
    project = await api("/projects", {
      name: nameInput.value,
      approval_policy: policy.value,
    });
    remember();
    clearDirty();
    await list();
    render();
  },
  "primary",
);
row.append(selectLabel, nameLabel, policyLabel, create);
top.append(row);
const status = el("div", "서버 저장 공간을 확인하는 중입니다.", "wf-status");
status.id = "wf-status";
status.setAttribute("role", "status");
status.setAttribute("aria-live", "polite");
top.append(status);
shell.append(top);
const steps = el("nav", undefined, "wf-steps");
steps.setAttribute("aria-label", "조치 단계");
shell.append(steps);
const grid = el("div", undefined, "wf-grid");
shell.append(grid);
const cards = {},
  forms = {};
const {
  questionBox,
  sourceCards,
  citationChoices,
  origin,
  compare,
  actualMeta,
  evidenceList,
  approvalMeta,
  checkResults,
  downloads,
  history,
  file,
} = buildWorkflowForms({
  el,
  button,
  grid,
  cards,
  forms,
  steps,
  jump,
  safe,
  act,
  formData,
  render,
  exportReport,
});
async function safe(fn) {
  if (busy) return;
  busy = true;
  setDisabled(true);
  try {
    await fn();
  } catch (error) {
    if (error.code === "STALE_VERSION" && project) {
      project = await api("/projects/" + project.id);
      render();
    }
    if (
      project &&
      actionRecovery.get(project.id) &&
      (!error.code ||
        [
          "GRAPH_OUTCOME_UNKNOWN",
          "GRAPH_OPERATION_IN_PROGRESS",
          "APPROVAL_IN_PROGRESS",
          "GRAPH_RESULT_INVALID",
          "IDEMPOTENCY_KEY_REUSED",
        ].includes(error.code))
    ) {
      showActionRecovery(error.message);
    } else {
      status.textContent = error.message;
    }
  } finally {
    busy = false;
    setDisabled(false);
  }
}
function setDisabled(value) {
  shell
    .querySelectorAll("button")
    .forEach(
      (b) =>
        (b.disabled = !b.dataset.previewNavigation && (value || showcase)),
    );
  selector.disabled = value;
  document.querySelector("#wf-inspect-report").disabled =
    value || !project || showcase;
  document.querySelector("#wf-export-report").disabled =
    value || !project || showcase;
  if (showcase)
    shell
      .querySelectorAll(
        "input:not([data-preview-navigation]),textarea,select:not([data-preview-navigation])",
      )
      .forEach((input) => {
        if (
          input.tagName === "SELECT" ||
          input.type === "checkbox" ||
          input.type === "file"
        )
          input.disabled = true;
        else input.readOnly = true;
      });
}
function remember() {
  if (showcase) return;
  try {
    localStorage.setItem("secubridge-workflow-project", project.id);
  } catch {}
}
function clearDirty() {
  Object.values(forms).forEach((f) => {
    f._dirty = false;
    f.reset();
    for (const error of f.querySelectorAll(".wf-field-error")) error.hidden = true;
    for (const control of f.querySelectorAll('[aria-invalid="true"]')) control.removeAttribute("aria-invalid");
  });
  workspaceNav?.reset();
}
async function list() {
  const options = await api("/projects");
  selector.replaceChildren(new Option("업무 프로젝트 선택", ""));
  for (const p of options)
    selector.append(new Option(`${p.name} · v${p.version}`, p.id));
  selector.value = project?.id || "";
}
selector.addEventListener("change", () =>
  safe(async () => {
    project = selector.value ? await api("/projects/" + selector.value) : null;
    clearDirty();
    if (project) remember();
    render();
    showPendingActionRecovery();
  }),
);
async function act(action, data = {}) {
  if (!project) throw Error("업무 프로젝트를 먼저 선택하세요.");
  const projectId = project.id;
  const request = {
    expected_version: project.version,
    request_id: crypto.randomUUID(),
    data,
  };
  actionRecovery.save(projectId, action, request);
  const stopProgress =
    action === "generate" && !showcase
      ? startGenerateProgress({
          api,
          projectId,
          requestId: request.request_id,
          target: document.querySelector("#wf-generate-progress"),
        })
      : () => {};
  try {
    project = await api(`/projects/${projectId}/actions/${action}`, request);
    stopProgress("ok");
  } catch (error) {
    stopProgress("error");
    if (
      error.code &&
      ![
        "GRAPH_OUTCOME_UNKNOWN",
        "GRAPH_OPERATION_IN_PROGRESS",
        "APPROVAL_IN_PROGRESS",
        "GRAPH_RESULT_INVALID",
        "IDEMPOTENCY_KEY_REUSED",
      ].includes(error.code)
    )
      actionRecovery.clear(projectId, request.request_id);
    throw error;
  }
  actionRecovery.clear(projectId, request.request_id);
  render();
  await list();
  status.textContent = `v${project.version} 저장됨 · ${project.approval_current ? "현재 내용 승인됨" : "승인 필요 또는 재승인 필요"}`;
}
function showPendingActionRecovery() {
  if (!project || !actionRecovery.get(project.id)) return;
  showActionRecovery("이전 생성·승인 요청의 응답이 끊겼습니다. 같은 요청 ID로 저장된 결과를 확인합니다.");
}
function showActionRecovery(message) {
  status.replaceChildren(document.createTextNode(`${message} `));
  const retry = el("button", "이전 결과 확인", "secondary");
  retry.type = "button";
  retry.addEventListener("click", () => safe(recoverAction));
  status.append(retry);
}
async function recoverAction() {
  if (!project) throw Error("업무 프로젝트를 먼저 선택하세요.");
  const pending = actionRecovery.get(project.id);
  if (!pending) throw Error("확인할 이전 요청이 없습니다.");
  project = await api(
    `/projects/${project.id}/actions/${pending.action}`,
    pending.request,
  );
  actionRecovery.clear(project.id, pending.request.request_id);
  render();
  await list();
  status.textContent = `v${project.version} 저장됨 · ${project.approval_current ? "현재 내용 승인됨" : "승인 필요 또는 재승인 필요"}`;
}
async function formData(key) {
  return collect(key);
}
function collect(key) {
  const f = forms[key],
    data = Object.fromEntries(new FormData(f));
  if (key === "environment") {
    data.technologies = {};
    for (const name of ["Java", "Spring", "eGovFrame", "MyBatis"]) {
      data.technologies[name] = data[name];
      delete data[name];
    }
  }
  if (key === "proposal")
    data.citation_ids = [
      ...citationChoices.querySelectorAll("input:checked"),
    ].map((i) => i.value);
  delete data.citation;
  if (key === "retest") {
    delete data.file;
    return encodeEvidence(data);
  }
  return data;
}
async function encodeEvidence(data) {
  const chosen = file.files[0];
  if (!chosen || chosen.size > 1048576 || !chosen.size)
    throw Error("1MB 이하의 증빙 파일을 선택하세요.");
  const bytes = new Uint8Array(await chosen.arrayBuffer());
  let binary = "";
  for (let i = 0; i < bytes.length; i += 8192)
    binary += String.fromCharCode(...bytes.subarray(i, i + 8192));
  return { ...data, filename: chosen.name, content_base64: btoa(binary) };
}
function jump(key) {
  showView("workflow");
  if (!project) {
    selector.focus();
    return;
  }
  workspaceNav?.reveal(key);
  const box = cards[key] || cards.inspection;
  box.open = true;
  box.scrollIntoView({ behavior: "smooth", block: "start" });
  box.querySelector("summary").focus();
}
function fill(key, values) {
  const f = forms[key];
  if (f._dirty) return;
  for (const [name, value] of Object.entries(values || {})) {
    const input = f.elements.namedItem(name);
    if (input && input.type !== "file" && typeof value === "string")
      input.value = value;
  }
}
function downloadLink(id, label) {
  const a = el("a", label, "wf-download");
  a.href = `/api/workflow/projects/${project.id}/artifacts/${id}`;
  a.setAttribute("download", "");
  return a;
}
async function exportReport() {
  await act("report");
  const last = project.state.reports.at(-1);
  downloadLink(last.id, "초안 다운로드").click();
  status.textContent = `결과서 초안 ${last.report_version} · 대상 v${last.target_version} 다운로드를 시작했습니다.`;
  reportDownloads.prepend(el("p", status.textContent, "wf-meta"));
}
function render() {
  renderWorkflow({
    project,
    showcase,
    busy,
    workspaceNav,
    reportReview,
    forms,
    grid,
    steps,
    status,
    questionBox,
    origin,
    compare,
    actualMeta,
    approvalMeta,
    evidenceList,
    checkResults,
    downloads,
    reportDownloads,
    history,
    sourceCards,
    citationChoices,
    setDisabled,
    fill,
    downloadLink,
    jump,
    act,
    button,
    el,
  });
}

document
  .querySelector("#wf-inspect-report")
  .addEventListener("click", () => safe(() => act("inspect")));
document
  .querySelector("#wf-export-report")
  .addEventListener("click", () => safe(exportReport));
document
  .querySelector("#wf-open-workspace")
  .addEventListener("click", () => jump("environment"));
reportReview = mountReportReview({ jump });
workspaceNav = mountWorkspaceNavigation({
  shell,
  top,
  steps,
  grid,
  cards,
  forms,
  sourceCards,
  getProject: () => project,
});
render();
safe(async () => {
  await list();
  let id;
  try {
    id = localStorage.getItem("secubridge-workflow-project");
  } catch {}
  if (showcase) id = showcaseData.id;
  if (id && [...selector.options].some((o) => o.value === id)) {
    project = await api("/projects/" + id);
    selector.value = id;
  }
  render();
  showPendingActionRecovery();
});
