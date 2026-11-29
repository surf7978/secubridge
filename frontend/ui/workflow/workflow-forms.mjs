// Form DOM construction; no persistence or readiness decisions.
export function buildWorkflowForms({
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
}) {
  function card(key, num, title, wide = false) {
    const box = el("details", undefined, "wf-card" + (wide ? " wf-wide" : ""));
    box.open = true;
    box.id = "wf-" + key;
    const summary = el("summary");
    summary.append(document.createTextNode(title));
    box.append(summary);
    grid.append(box);
    cards[key] = box;
    steps.append(button(num + " " + title, () => jump(key)));
    return box;
  }
  function field(
    form,
    key,
    label,
    { area = false, code = false, required = true, type = "text" } = {},
  ) {
    const l = el("label", label),
      i = el(area ? "textarea" : "input");
    i.name = key;
    i.id = `wf-input-${form.dataset.key}-${key}`;
    if (!area) i.type = type;
    i.required = required;
    if (code) i.dataset.code = "true";
    const error = el("span", undefined, "wf-field-error");
    const condition = el("span", undefined, "wf-field-condition");
    error.id = `${i.id}-error`;
    condition.id = `${i.id}-condition`;
    error.hidden = condition.hidden = true;
    i.setAttribute("aria-describedby", `${error.id} ${condition.id}`);
    i.addEventListener("invalid", () => {
      error.textContent = i.validity.valueMissing ? "이 항목을 입력하세요." : i.validationMessage;
      error.hidden = false;
      i.setAttribute("aria-invalid", "true");
    });
    i.addEventListener("input", () => {
      error.hidden = true;
      condition.hidden = true;
      i.removeAttribute("aria-invalid");
    });
    l.append(i, error, condition);
    form.append(l);
    return i;
  }
  function form(key, box, fields, action = key) {
    const f = el("form");
    f.dataset.key = key;
    for (const [name, label, options] of fields) field(f, name, label, options);
    const save = el("button", "저장", "primary");
    save.type = "submit";
    f.append(save);
    f.addEventListener("input", () => {
      f._dirty = true;
    });
    f.addEventListener("submit", (e) => {
      e.preventDefault();
      safe(async () => {
        await act(action, await formData(key));
        f._dirty = false;
        render();
      });
    });
    box.append(f);
    forms[key] = f;
    return f;
  }
  const environment = card("environment", "01", "프로젝트 환경");
  form("environment", environment, [
    ["Java", "Java 버전"],
    ["Spring", "Spring 버전 또는 미사용"],
    ["eGovFrame", "전자정부프레임워크 버전 또는 미사용"],
    ["MyBatis", "MyBatis 버전"],
    ["security_requirements", "프로젝트 보안 요구사항", { area: true }],
    ["constraints", "변경 제약 (없으면 없음)", { area: true }],
    ["standard_document", "적용 기준 문서"],
    ["standard_edition", "판본 또는 적용 시점"],
  ]);
  const questionBox = el("div", undefined, "wf-questions");
  environment.append(questionBox);
  const findingForm = form("finding", card("finding", "02", "지적사항"), [
    ["title", "지적사항명"],
    ["description", "최초 지적사항 내용", { area: true }],
    ["code_version", "수정 전 코드 버전"],
    ["before_code", "수정 전 코드", { area: true, code: true }],
    ["parameter_type", "Java 파라미터 타입"],
    [
      "identifier_policy",
      "식별자 치환인 경우 허용 목록·처리 정책",
      { area: true, required: false },
    ],
  ]);
  const contextLabel = el("label", "치환 대상의 위치"),
    bindingContext = el("select");
  bindingContext.name = "binding_context";
  bindingContext.id = "wf-input-finding-binding_context";
  const bindingNote = el("span", undefined, "wf-field-condition");
  bindingNote.id = `${bindingContext.id}-condition`;
  bindingNote.hidden = true;
  bindingContext.setAttribute("aria-describedby", bindingNote.id);
  bindingContext.addEventListener("input", () => { bindingNote.hidden = true; });
  for (const [v, t] of [
    ["UNKNOWN", "미확인 · 추가 확인 필요"],
    ["VALUE", "값 매개변수 위치"],
    ["IDENTIFIER", "컬럼·테이블 등 식별자 위치"],
  ])
    bindingContext.append(new Option(t, v));
  contextLabel.append(bindingContext, bindingNote);
  findingForm.insertBefore(contextLabel, findingForm.lastChild);
  const sourcesBox = card("sources", "03", "공식 근거 검색·검토", true);
  sourcesBox.append(
    el(
      "p",
      "검색한 문서의 발췌문과 쪽수를 확인하고, 수정 내용에 사용할 근거를 검토하세요.",
    ),
    button("현재 지적사항의 근거 검색", () => act("retrieve")),
  );
  const sourceCards = el("div");
  sourcesBox.append(sourceCards);
  const proposalBox = card("proposal", "04", "근거가 연결된 수정안", true);
  proposalBox.append(
    el(
      "p",
      "AI 초안의 출처를 확인한 뒤 담당자가 검토한 수정안을 저장하세요.",
    ),
    button("연결된 모델로 수정안 작성", () => act("generate"), "primary"),
  );
  const generateProgress = el("div", undefined, "wf-generate-progress");
  generateProgress.id = "wf-generate-progress";
  generateProgress.setAttribute("aria-live", "polite");
  generateProgress.hidden = true;
  proposalBox.append(generateProgress);
  const origin = el("section", undefined, "wf-draft");
  origin.setAttribute("aria-label", "AI 초안과 담당자 수정안");
  proposalBox.append(origin, el("h3", "담당자 수정안 입력", "wf-form-heading"));
  const proposalForm = form("proposal", proposalBox, [
    ["reason", "수정 이유", { area: true }],
    ["conditions", "적용 조건", { area: true }],
    ["after_code", "수정 후 코드 (검토안)", { area: true, code: true }],
    ["application_reason", "이 수정에 공식 근거를 적용한 이유", { area: true }],
    ["retest_items", "재검사 항목", { area: true }],
    ["unknowns", "미확인 사항", { area: true, required: false }],
  ]);
  const citationChoices = el("fieldset");
  citationChoices.append(el("legend", "현재 검색한 자료에서 인용 선택"));
  proposalForm.insertBefore(citationChoices, proposalForm.lastChild);
  const compare = el("div", undefined, "wf-code-grid");
  const actualBox = card("actual", "05", "실제 수정 등록");
  const comparison = el("details", undefined, "wf-code-comparison");
  comparison.open = true;
  comparison.append(el("summary", "수정 전·검토안·실제 적용 코드 비교"), compare);
  actualBox.append(comparison);
  const actualForm = form("actual", actualBox, [
    ["code_version", "실제 코드 버전"],
    ["change_summary", "실제 변경 내용", { area: true }],
    ["code", "실제 적용 코드", { area: true, code: true }],
  ]);
  const stateLabel = el("label", "사용자 기재 조치 상태"),
    claimed = el("select");
  claimed.name = "claimed_status";
  claimed.append(
    new Option("조치 진행 중", "IN_PROGRESS"),
    new Option("조치 완료로 기재 (검사·승인과 별도)", "COMPLETED"),
  );
  stateLabel.append(claimed);
  actualForm.insertBefore(stateLabel, actualForm.lastChild);
  const actualMeta = el("p", undefined, "wf-meta");
  actualMeta.id = "wf-actual-meta";
  actualBox.append(actualMeta);
  const retestBox = card("retest", "06", "재검사 증빙 등록");
  retestBox.append(
    el(
      "p",
      "파일은 최대 1MB입니다. 등록된 증빙은 사용자 제공·미검증 상태로 표시됩니다.",
    ),
  );
  const retestForm = form("retest", retestBox, [
    ["target_version", "검사 대상 코드 버전"],
    ["target_hash", "검사 대상 SHA-256"],
    [
      "performed_at",
      "실행 시각 (시차 포함 ISO, 예: 2026-10-30T09:00:00+09:00)",
    ],
    ["performed_by", "신고된 검사 수행자"],
    ["tool", "검사 방식·도구"],
    ["tool_version", "도구·규칙 버전"],
    ["summary", "결과와 증빙 설명", { area: true }],
  ]);
  const resultLabel = el("label", "사용자가 신고한 검사 결과"),
    resultSelect = el("select");
  resultSelect.name = "result";
  for (const [v, t] of [
    ["UNKNOWN", "미확인"],
    ["PASSED", "성공으로 신고"],
    ["FAILED", "실패로 신고"],
  ])
    resultSelect.append(new Option(t, v));
  resultLabel.append(resultSelect);
  retestForm.insertBefore(resultLabel, retestForm.lastChild);
  const file = field(retestForm, "file", "증빙 파일", { type: "file" });
  file.id = "wf-evidence";
  retestForm.insertBefore(file.parentElement, retestForm.lastChild);
  const evidenceList = el("div");
  retestBox.append(evidenceList);
  const approvalBox = card("approval", "07", "담당자 승인");
  approvalBox.append(
    el(
      "p",
      "승인 정책에 따른 담당자가 검토합니다. 담당자 신원은 서버 인증에서 가져오며, 승인 이후 내용 변경 시 재검토가 필요합니다.",
    ),
  );
  form(
    "approval",
    approvalBox,
    [["note", "검토·승인 의견", { area: true }]],
    "approve",
  );
  approvalBox.append(button("반려", async () => act("reject", await formData("approval"))));
  const approvalMeta = el("div", undefined, "wf-meta");
  approvalBox.append(approvalMeta);
  const checkBox = card("inspection", "08", "제출 준비 검사·결과서", true);
  checkBox.append(
    el(
      "p",
      "누락·모순과 대상 버전을 서버에서 검사합니다. 보안 안전성이나 법적 적합성을 보장하지 않습니다.",
    ),
  );
  const controls = el("div", undefined, "wf-actions");
  controls.append(
    button("제출 준비 검사", () => act("inspect"), "primary"),
    button("결과서 초안 출력", exportReport),
  );
  checkBox.append(controls);
  const checkResults = el("div");
  checkBox.append(checkResults);
  const downloads = el("div");
  checkBox.append(downloads);
  const historyBox = card("history", "09", "버전·검토 이력", true),
    history = el("div", undefined, "wf-history");
  historyBox.append(history);

  return {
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
  };
}
