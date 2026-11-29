// Render server-owned state using text/value DOM assignments.
const conditions = [
  ["Java의", "environment", "Java"], ["Spring의", "environment", "Spring"],
  ["전자정부프레임워크의", "environment", "eGovFrame"], ["MyBatis의", "environment", "MyBatis"],
  ["프로젝트 보안 요구사항", "environment", "security_requirements"], ["라이브러리 추가", "environment", "constraints"],
  ["적용 기준 문서를", "environment", "standard_document"], ["적용 기준의 판본", "environment", "standard_edition"],
  ["치환 대상이", "finding", "binding_context"], ["바인딩 대상의", "finding", "parameter_type"],
  ["동적 식별자의", "finding", "identifier_policy"],
];

const changeLabels = {
  create: "프로젝트 생성", environment: "환경 저장", finding: "지적사항 등록", retrieve: "근거 검색",
  generate: "AI 초안 생성", proposal: "담당자 수정안 저장", actual: "실제 수정 등록", retest: "재검사 증빙 등록",
  citation_review: "근거 검토", approve: "승인", reject: "반려", inspect: "제출 준비 검사", report: "결과서 출력",
};

function pageLabel(source) {
  return source.page_label || (source.page_start
    ? `${source.page_start}${source.page_end && source.page_end !== source.page_start ? `–${source.page_end}` : ""}쪽`
    : "쪽수 미확인");
}

export function renderWorkflow({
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
}) {
  function sourceLink(label, url) {
    if (!url) return el("span", label);
    try {
      const parsed = new URL(url);
      if (!["https:", "http:"].includes(parsed.protocol) || parsed.username || parsed.password)
        return el("span", label);
      const link = el("a", label);
      link.href = parsed.href;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      return link;
    } catch {
      return el("span", label);
    }
  }
  function renderChecks(container, check) {
    if (container.id === "wf-report-results" && reportReview) {
      reportReview.render(check, project, showcase);
      return;
    }
    container.replaceChildren();
    if (!check) return;
    if (showcase)
      container.append(
        el(
          "p",
          "화면 예시 · 실제 서버 검사는 수행하지 않았습니다.",
          "wf-status",
        ),
      );
    container.append(
      el(
        "p",
        `검사 대상 v${check.target_version} · ${check.performed_at} · ${check.ruleset}`,
        "wf-meta",
      ),
    );
    if (check.target_content_hash !== project.content_hash)
      container.append(
        el("p", "검사 이후 내용이 바뀌었습니다. 다시 검사하세요.", "wf-status"),
      );
    const list = el("div", undefined, "wf-results");
    for (const item of check.items) {
      const box = el("article", undefined, "wf-result");
      box.dataset.status = item.status;
      box.append(
        el("h3", item.label),
        el("strong", item.status),
        el("p", item.reason),
        el("p", item.fix),
        button("해당 화면에서 확인 →", () => jump(item.screen)),
      );
      list.append(box);
    }
    container.append(list, el("p", check.disclaimer));
  }
  function renderSources(state) {
    const selectedCitations = new Set(
      forms.proposal._dirty
        ? [...citationChoices.querySelectorAll("input:checked")].map(
            (input) => input.value,
          )
        : state.proposal?.citation_ids || [],
    );
    sourceCards.replaceChildren();
    citationChoices.replaceChildren(
      el("legend", "현재 검색한 자료에서 인용 선택"),
    );
    for (const s of state.retrieval?.sources || []) {
      const box = el("article", undefined, "wf-source");
      box.dataset.sourceId = s.id;
      box.dataset.location = [s.edition, s.page ? `${s.page}쪽` : s.section].filter(Boolean).join(" · ");
      box.append(
        el("h3", s.title || "문서명 미확인"),
        el(
          "div",
          `판본 ${s.edition || "미확인"} · ${s.section || "항목·절 미확인"}${s.format === "pdf" ? ` · ${s.page ? `${s.page}쪽` : "쪽수 미확인"}` : ""}`,
          "wf-meta",
        ),
        el("pre", s.quote),
        el(
          "p",
          "이 수정에 적용한 이유: " +
            (state.proposal?.citation_ids.includes(s.id)
              ? state.proposal.application_reason
              : "수정안 인용·적용 이유 미등록"),
        ),
      );
      if (s.source_url) box.append(sourceLink("원문 열기 ↗", s.source_url));
      if (s.pdf_available) {
        const a = el("a", "PDF 페이지 열기 ↗");
        a.href = `/api/workflow/projects/${project.id}/sources/${encodeURIComponent(s.id)}/pdf#page=${s.page || 1}`;
        a.target = "_blank";
        a.rel = "noopener noreferrer";
        box.append(a);
      }
      const review = project.citation_support?.[s.id];
      box.append(
        el(
          "p",
          (showcase
            ? "미리보기용 카드 · 실제 인용 검증 미실시 · 원문 지지 여부: "
            : "ID: 검색 회차에 존재 · 원문 지지 여부: ") +
            (review
              ? review.supports_claim
                ? "담당자 지지 검토"
                : "담당자 부적합 검토"
              : "미확인"),
        ),
      );
      const label = el(
          "label",
          "원문과 수정 주장 사이의 적용 적합성 검토 의견",
        ),
        rationale = el("textarea");
      rationale.value = review?.rationale || "";
      label.append(rationale);
      box.append(
        label,
        button("지지함으로 검토", () => {
          if (!rationale.value.trim()) throw Error("검토 의견을 입력하세요.");
          return act("citation_review", {
            citation_id: s.id,
            supports_claim: true,
            rationale: rationale.value,
          });
        }),
        button("부적합으로 검토", () => {
          if (!rationale.value.trim()) throw Error("검토 의견을 입력하세요.");
          return act("citation_review", {
            citation_id: s.id,
            supports_claim: false,
            rationale: rationale.value,
          });
        }),
      );
      sourceCards.append(box);
      const labelChoice = el("label", undefined, "wf-check"),
        input = el("input");
      input.type = "checkbox";
      input.name = "citation";
      input.value = s.id;
      input.checked = selectedCitations.has(s.id);
      labelChoice.append(
        input,
        document.createTextNode([s.title, box.dataset.location].filter(Boolean).join(" · ")),
      );
      citationChoices.append(labelChoice);
    }
  }

  const s = project?.state;
  grid.hidden = steps.hidden = !project;
  const approvalPolicy = project?.policy === "TEAM_REVIEW"
    ? "GCP IAM 팀원 검토"
    : "생성자 전용";
  status.textContent = project
    ? `업무 v${project.version} · 승인 정책 ${approvalPolicy} · 모델: ${project.model_status === "CONNECTED" ? "연결됨" : "연결 전"}`
    : "업무 프로젝트를 만들거나 선택하세요.";
  const latest = s?.inspections?.at(-1);
  const currentCheck = latest && latest.target_content_hash === project.content_hash;
  const reviewCount = currentCheck ? latest.items.filter((item) => ["미확인", "보완 필요"].includes(item.status)).length : null;
  document.querySelector("#wf-report-target").textContent = project
    ? `${project.name} · 출력 대상 v${project.version} · ${project.approval_current ? "현재 내용 승인됨" : "승인 필요"} · ${reviewCount === null ? "현재 내용의 준비 검사 필요" : `보완·미확인 ${reviewCount}건`}`
    : "조치 작업 공간에서 업무 프로젝트를 선택하세요.";
  setDisabled(busy);
  if (!s) {
    workspaceNav?.update();
    reportReview?.render(null, null, showcase);
    return;
  }
  fill("environment", { ...s.environment, ...s.environment.technologies });
  fill("finding", s.finding);
  fill("proposal", s.proposal);
  fill("actual", s.actual);
  if (!forms.retest._dirty && s.actual)
    fill("retest", {
      target_version: s.actual.code_version,
      target_hash: s.actual.code_hash,
    });
  questionBox.replaceChildren();
  for (const form of [forms.environment, forms.finding])
    for (const note of form.querySelectorAll(".wf-field-condition")) note.hidden = true;
  for (const question of project.questions) {
    const match = conditions.find(([prefix]) => question.startsWith(prefix));
    const field = match && forms[match[1]].elements.namedItem(match[2]);
    const inline = field && document.getElementById(`${field.id}-condition`);
    if (inline) {
      inline.textContent = question;
      inline.hidden = false;
    } else questionBox.append(el("p", question));
  }
  questionBox.hidden = !questionBox.childElementCount;
  renderSources(s);
  origin.replaceChildren();
  if (s.graph_draft) {
    const graph = s.graph_draft;
    origin.append(el("h3", "LangGraph 초안 · 검토용"));
    const claims = el("ol", undefined, "wf-claim-list");
    for (const claim of graph.claims || []) {
      const entry = el("li");
      entry.append(el("p", claim.text));
      const sources = el("ul", undefined, "wf-claim-sources");
      for (const source of claim.citations || []) {
        const citation = el("li");
        citation.append(sourceLink(`${source.document_title || "문서명 미확인"} · ${pageLabel(source)}`, source.source_url));
        sources.append(citation);
      }
      entry.append(sources);
      claims.append(entry);
    }
    origin.append(claims);
  } else if (s.graph_result?.status === "no_result") {
    origin.append(el("p", "AI 초안을 만들지 못했습니다. 검색 근거를 확인하고 수정안을 직접 입력할 수 있습니다."));
  }
  if (s.proposal) origin.append(el("p", `저장된 수정안 v${s.proposal.version} · ${showcase ? "화면 예시" : s.proposal.origin === "HUMAN_ENTERED" ? "담당자 직접 입력" : "모델 생성·검토 필요"}`, "wf-meta"));
  origin.hidden = origin.childElementCount === 0;
  compare.replaceChildren();
  for (const [label, version, code] of [
    ["수정 전", s.finding?.code_version, s.finding?.before_code],
    ["수정 후 검토안", s.proposal && `수정안 v${s.proposal.version}`, s.proposal?.after_code],
    ["실제 적용 코드", s.actual?.code_version, s.actual?.code],
  ]) {
    const box = el("div", undefined, "code-card wf-code");
    box.append(el("h3", label), el("p", version || "미등록", "wf-meta"), el("pre", code || "저장된 코드가 없습니다."));
    compare.append(box);
  }
  actualMeta.textContent = s.actual
    ? `실제 코드 ${s.actual.code_version}\nSHA-256 ${s.actual.code_hash}`
    : "실제 수정 미등록";
  const currentApproval = [...s.approvals].reverse().find((a) => a.content_hash === project.content_hash);
  const previousApproval = s.approvals.at(-1);
  approvalMeta.replaceChildren(el("strong", project.approval_current
    ? `현재 내용 승인됨${currentApproval ? ` · 승인 대상 v${currentApproval.target_version}` : ""}`
    : previousApproval ? "재승인 필요" : "승인 대기"));
  if (!project.approval_current && previousApproval)
    approvalMeta.append(el("p", `v${previousApproval.target_version} 승인 이후 작업 내용 또는 증빙이 바뀌었습니다.`));
  for (const a of [...s.approvals].reverse())
    approvalMeta.append(el("div", `대상 v${a.target_version} · ${a.review_scope === "WORKSPACE_REVISION" ? "업무 버전 재승인" : "승인"} · ${a.reviewer}`));
  for (const d of s.graph_decisions || [])
    if (d.decision === "rejected") approvalMeta.append(el("div", `반려 · 대상 v${d.target_version} · ${d.reviewer} · ${d.approved_at}`));
  evidenceList.replaceChildren();
  for (const r of s.retests) {
    const item = el("article", undefined, "wf-evidence-item");
    item.append(el("strong", r.filename), el("span", "사용자 제공·미검증", "wf-evidence-state"),
      el("p", `검사 대상 ${r.target_version} · 신고 결과 ${{ PASSED: "성공", FAILED: "실패", UNKNOWN: "미확인" }[r.result] || "미확인"}`, "wf-meta"),
      downloadLink(r.artifact_id, "증빙 다운로드"));
    evidenceList.append(item);
  }
  const check = s.inspections.at(-1);
  renderChecks(checkResults, check);
  renderChecks(document.querySelector("#wf-report-results"), check);
  downloads.replaceChildren();
  reportDownloads.replaceChildren();
  for (const r of s.reports || [])
    reportDownloads.append(
      downloadLink(
        r.id,
        `결과서 초안 ${r.report_version} · 대상 v${r.target_version} · 미완료 ${r.incomplete_count}건`,
      ),
    );
  for (const r of s.reports || [])
    downloads.append(
      downloadLink(
        r.id,
        `결과서 초안 ${r.report_version} · 대상 v${r.target_version} · 미완료 ${r.incomplete_count}건`,
      ),
    );
  history.replaceChildren();
  const timeline = el("ol", undefined, "wf-timeline");
  for (const entry of [...(project.history || [])].reverse()) {
    const item = el("li");
    const when = new Date(entry.created_at);
    item.append(el("span", `v${entry.version}`, "wf-history-version"),
      el("strong", changeLabels[entry.action] || entry.action),
      el("span", [entry.actor_id, Number.isNaN(when.getTime()) ? entry.created_at : when.toLocaleString("ko-KR")].join(" · "), "wf-meta"));
    timeline.append(item);
  }
  history.append(timeline.childElementCount ? timeline : el("p", "저장된 변경 이력이 없습니다."));
  workspaceNav?.update();
  if (showcase) {
    status.textContent =
      "공개 화면 미리보기 · 모든 내용은 합성 예시입니다.\n실제 업무 저장·생성 모델·근거 검증·재검사·승인은 연결 전입니다. 입력·변경 버튼은 비활성화되어 있습니다.";
    document.querySelector("#wf-report-target").textContent =
      "공개 화면 미리보기 · 실제 서버 검사·업무 결과서 출력은 연결 전입니다.";
    setDisabled(busy);
  }
}
