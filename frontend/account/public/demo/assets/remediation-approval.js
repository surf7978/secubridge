(() => {
  const byId = (id) => document.getElementById(id);
  const form = byId("remediation-form");
  const result = byId("result");
  const status = byId("result-status");
  const claims = byId("claims");
  const diagnostics = byId("workflow-diagnostics");
  const actions = byId("decision-actions");
  const message = byId("message");
  let pending = null;
  let busy = false;

  function say(text, kind = "") {
    message.textContent = text;
    message.dataset.kind = kind;
  }
  function apiError(response, body) {
    const code = body?.detail?.code || body?.code || `HTTP_${response.status}`;
    const messages = {
      AUTHENTICATION_REQUIRED: "Bearer 토큰이 필요합니다.",
      ADMIN_ACCESS_REQUIRED: "관리자 코드 인증이 필요합니다.",
      JWT_INVALID: "토큰이 유효하지 않거나 만료되었습니다.",
      REVIEWER_ROLE_REQUIRED: "이 계정에는 프로젝트 검토자 권한이 없습니다.",
      PROJECT_FORBIDDEN: "이 프로젝트를 검토할 권한이 없습니다.",
      EXECUTION_FORBIDDEN: "실행 기록에 접근할 수 없습니다.",
      DEMO_RESULT_NOT_APPROVABLE: "데모 결과는 승인할 수 없습니다.",
      APPROVAL_IN_PROGRESS: "다른 승인 요청을 처리 중입니다. 잠시 후 상태를 확인하세요.",
      APPROVAL_NOT_PENDING: "이 실행은 승인 대기 상태가 아닙니다.",
      DRAFT_ID_MISMATCH: "초안 ID가 현재 실행과 일치하지 않습니다.",
      DECISION_ALREADY_RECORDED: "이 실행에는 이미 다른 결정이 기록됐습니다.",
      EXECUTION_NOT_FOUND: "실행을 찾을 수 없습니다. 프로젝트 ID와 실행 ID를 확인하세요.",
      WORKFLOW_RUNTIME: "승인 백엔드가 연결되지 않았습니다.",
    };
    return `${messages[code] || "요청을 처리하지 못했습니다."} (${code})`;
  }
  async function callApi(path, body) {
    const token = byId("reviewer-token").value.trim().replace(/^Bearer\s+/i, "");
    if (!token) throw Error("검토자 Bearer 토큰을 입력하세요.");
    if (!byId("project-id").value.trim()) throw Error("프로젝트 ID를 입력하세요.");
    const route = path.replace(/^\/v1\/remediation\/answer/, "/api/remediation/answer");
    const response = await fetch(route, {
      method: "POST",
      credentials: "same-origin",
      cache: "no-store",
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
      body: JSON.stringify(body),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw Error(apiError(response, data));
    return data;
  }
  function renderClaim(item) {
    const card = document.createElement("article");
    card.className = "claim";
    const text = document.createElement("p");
    text.textContent = typeof item?.text === "string" ? item.text : "내용이 없는 주장입니다.";
    card.append(text);
    for (const citation of Array.isArray(item?.citations) ? item.citations : []) {
      const source = document.createElement("div");
      source.className = "citation";
      const title = citation.document_title || citation.title || citation.doc_id || citation.chunk_id || "출처 정보 없음";
      const location = citation.page_label ? ` · ${citation.page_label}` : citation.page_index != null ? ` · ${Number(citation.page_index) + 1}쪽` : "";
      const url = typeof citation.source_url === "string" ? citation.source_url : "";
      let safeUrl = null;
      try {
        const parsed = new URL(url, window.location.origin);
        if (["http:", "https:"].includes(parsed.protocol)) safeUrl = parsed.href;
      } catch { /* Display source metadata as plain text when URL parsing fails. */ }
      if (safeUrl) {
        const link = document.createElement("a");
        link.href = safeUrl;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        link.textContent = `근거: ${title}${location}`;
        source.append(link);
      } else source.textContent = `근거: ${title}${location}`;
      card.append(source);
    }
    return card;
  }
  function renderDiagnostics(data) {
    diagnostics.replaceChildren();
    diagnostics.hidden = true;
    if (!data || data.mode === "demo") return;

    const cards = [];
    const decision = data.routing_decision;
    const tasks = {
      map_standard: "공식 기준 매핑",
      fix_plan: "수정안 검토",
      recheck_items: "재검사 항목 정리",
    };
    if (decision && typeof decision === "object" &&
        (decision.task === null || (typeof decision.task === "string" && Object.hasOwn(tasks, decision.task))) &&
        typeof decision.reason === "string" && decision.reason.length > 0 &&
        decision.reason.length <= 1200) {
      const card = document.createElement("article");
      card.className = "workflow-diagnostic";
      const title = document.createElement("h3");
      title.textContent = "Supervisor 선택";
      const selected = document.createElement("p");
      selected.textContent = `선택 태스크: ${decision.task === null ? "없음 · 요청 보류" : tasks[decision.task]}`;
      const reason = document.createElement("p");
      reason.className = "workflow-diagnostic-reason";
      reason.textContent = `선택 이유: ${decision.reason}`;
      card.append(title, selected, reason);
      cards.push(card);
    }

    const errorMessages = {
      G4_RETRIEVAL_HASH_MISMATCH: "검색 근거의 버전이 일치하지 않아 전문 검토를 중단했습니다.",
      G4_RETRIEVAL_SNAPSHOT_INVALID: "전문 검토에 사용할 검색 근거를 확인하지 못했습니다.",
      G4_SUBAGENT_INPUT_INVALID: "전문 에이전트 입력을 검증하지 못했습니다.",
      G4_SUBAGENT_OUTPUT_INVALID: "전문 에이전트 결과 형식 검증에 실패했습니다.",
      G4_SUBAGENT_CITATION_OUTSIDE_CANDIDATES: "전문 결과가 현재 검색 후보에 없는 근거를 참조했습니다.",
      G4_SUBAGENT_CITATION_NOT_READ: "전문 결과가 실제로 읽지 않은 근거를 참조했습니다.",
      G4_SUBAGENT_DEMO_RECORDING_REQUIRED: "전문 경로에 필요한 데모 기록이 없습니다.",
      G4_DUPLICATE_EVIDENCE_CHUNK_ID: "전문 결과에서 중복 근거 항목을 발견했습니다.",
      G4_EVIDENCE_REVIEW_EMPTY: "기준·근거 전문 검토 결과가 비어 있습니다.",
      G4_REMEDIATION_REVIEW_EMPTY: "조치·재검사 전문 검토 결과가 비어 있습니다.",
      G4_ROUTE_INVALID: "전문 경로의 선택 결과를 검증하지 못했습니다.",
      G4_SUBAGENT_BUDGET_EXCEEDED: "전문 에이전트 호출 한도에 도달했습니다.",
      G4_SUBAGENT_INVOCATION_FAILED: "전문 에이전트 실행에 실패했습니다.",
      G4_ORCHESTRATION_MODE_CONFLICT: "전문 실행 모드 설정이 충돌했습니다.",
    };
    const statuses = {
      failed: "실패",
      budget_exceeded: "호출 한도 초과",
      invalid_output: "결과 검증 실패",
    };
    const errorCode = typeof data.multi_agent_error_type === "string" &&
      Object.hasOwn(errorMessages, data.multi_agent_error_type)
      ? data.multi_agent_error_type
      : null;
    const failedStatus = typeof data.multi_agent_status === "string" &&
      Object.hasOwn(statuses, data.multi_agent_status);
    if (errorCode || failedStatus) {
      const card = document.createElement("article");
      card.className = "workflow-diagnostic workflow-diagnostic-error";
      const title = document.createElement("h3");
      title.textContent = "G4 전문 에이전트";
      const state = document.createElement("p");
      state.textContent = `전문 경로 상태: ${failedStatus ? statuses[data.multi_agent_status] : "오류"}`;
      card.append(title, state);
      if (errorCode) {
        const message = document.createElement("p");
        message.textContent = errorMessages[errorCode];
        const code = document.createElement("code");
        code.textContent = errorCode;
        card.append(message, code);
      } else {
        const message = document.createElement("p");
        message.textContent = "전문 경로 실행 중 오류가 발생했습니다. 내부 오류 내용은 표시하지 않습니다.";
        card.append(message);
      }
      cards.push(card);
    }

    diagnostics.append(...cards);
    diagnostics.hidden = cards.length === 0;
  }
  function showResponse(data) {
    pending = data;
    result.hidden = false;
    status.textContent = data.status || "상태 미확인";
    status.dataset.state = data.status || "unknown";
    renderDiagnostics(data);
    const meta = byId("result-meta");
    meta.replaceChildren();
    for (const [label, value] of [["프로젝트", byId("project-id").value.trim()], ["실행", data.execution_id], ["초안", data.draft_id], ["모드", data.mode]]) {
      if (!value) continue;
      const item = document.createElement("span");
      item.textContent = `${label}: ${value}`;
      meta.append(item);
    }
    claims.replaceChildren();
    if (Array.isArray(data.claims) && data.claims.length) data.claims.forEach((claim) => claims.append(renderClaim(claim)));
    else {
      const empty = document.createElement("p");
      empty.className = "empty-claims";
      empty.textContent = data.failure_reason || "검토할 조치 주장이 없습니다.";
      claims.append(empty);
    }
    const validPending = data.status === "pending_approval" && typeof data.execution_id === "string" && /^[0-9a-f]{32}$/.test(data.execution_id) && typeof data.draft_id === "string" && data.draft_id.length > 0;
    actions.hidden = !validPending || data.mode !== "live";
    byId("decision-note").textContent = data.mode === "demo"
      ? "데모 응답입니다. 실제 조치 초안과 승인 결과로 사용하지 않습니다."
      : validPending
        ? "내용과 근거를 확인한 뒤 결정을 선택하세요. 최종 권한과 프로젝트 범위는 서버가 다시 검사합니다."
        : "승인 가능한 대기 초안이 아닙니다.";
  }
  function setBusy(value) {
    busy = value;
    form.querySelectorAll("button").forEach((button) => { button.disabled = value; });
    actions.querySelectorAll("button").forEach((button) => { button.disabled = value; });
    byId("load-pending").disabled = value;
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (busy) return;
    result.hidden = true;
    actions.hidden = true;
    say("조치 초안을 요청하고 있습니다.");
    setBusy(true);
    try {
      const data = await callApi("/v1/remediation/answer", {
        project_id: byId("project-id").value.trim(),
        task: byId("task").value,
        finding_text: byId("finding").value.trim(),
        code_snippet: byId("code").value || null,
        code_analysis_required: byId("code-required").checked,
      });
      showResponse(data);
      say(data.status === "pending_approval" ? "검토 대기 초안을 불러왔습니다." : "API 응답을 확인하세요.", "success");
      result.scrollIntoView({ behavior: "smooth", block: "start" });
    } catch (error) {
      say(error.message || "요청을 처리하지 못했습니다.", "error");
    } finally { setBusy(false); }
  });

  async function decide(approved) {
    if (busy || pending?.status !== "pending_approval" || pending.mode !== "live") return;
    setBusy(true);
    say(approved ? "승인을 기록하고 있습니다." : "반려를 기록하고 있습니다.");
    try {
      const data = await callApi(`/v1/remediation/answer/${encodeURIComponent(pending.execution_id)}/approval`, {
        project_id: byId("project-id").value.trim(),
        draft_id: pending.draft_id,
        approved,
      });
      showResponse(data);
      say(data.status === (approved ? "approved" : "rejected") ? "결정이 기록되었습니다." : "서버의 현재 상태를 표시했습니다.", "success");
    } catch (error) {
      say(error.message || "결정을 기록하지 못했습니다.", "error");
    } finally { setBusy(false); }
  }
  byId("approve").addEventListener("click", () => decide(true));
  byId("reject").addEventListener("click", () => decide(false));
  byId("load-pending").addEventListener("click", () => {
    try {
      const imported = JSON.parse(byId("pending-json").value);
      if (imported?.status !== "pending_approval" || imported?.mode !== "live" ||
          typeof imported.execution_id !== "string" || !/^[0-9a-f]{32}$/.test(imported.execution_id) ||
          typeof imported.draft_id !== "string" || !imported.draft_id) {
        throw Error("실제 pending_approval 응답과 실행·초안 ID가 필요합니다.");
      }
      showResponse(imported);
      say("기존 대기 초안을 불러왔습니다. 승인자는 서버 권한 검사를 통과해야 합니다.", "success");
      result.scrollIntoView({ behavior: "smooth", block: "start" });
    } catch (error) {
      say(error.message || "JSON 형식을 확인하세요.", "error");
    }
  });
  window.addEventListener("pagehide", () => { byId("reviewer-token").value = ""; });
})();
