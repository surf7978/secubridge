// Request transport only; all workflow decisions stay on the server.
export function createWorkflowClient({
  showcase = false,
  showcaseData = null,
  fetchImpl = globalThis.fetch,
} = {}) {
  const errors = {
    AUTH_BRIDGE_NOT_CONFIGURED:
      "업무 저장 공간에 로그인 연결이 필요합니다. 현재 로그인과 서버 업무 인증 연결은 별도로 준비 중입니다.",
    LANGGRAPH_BRIDGE_NOT_CONFIGURED:
      "실제 생성·승인 연결을 준비 중입니다. 저장된 업무 기록은 유지됩니다.",
    GRAPH_OUTCOME_UNKNOWN:
      "이전 생성·승인 결과를 확인하지 못해 자동 재실행하지 않았습니다. 결과 확인이 계속 안 되면 운영자 복구가 필요합니다.",
    GRAPH_OPERATION_ABANDONED:
      "운영자가 이전 작업을 종료해 재실행할 수 없습니다. 현재 내용을 확인한 뒤 새 요청으로 시작해 주세요.",
    GRAPH_OPERATION_IN_PROGRESS: "이 프로젝트에서 생성 또는 승인 작업이 진행 중입니다.",
    GRAPH_DRAFT_STALE: "환경이나 지적사항이 바뀌었습니다. 새 초안을 생성해 주세요.",
    GRAPH_DRAFT_REQUIRED: "먼저 LangGraph 초안을 생성해 주세요.",
    GRAPH_DECISION_ALREADY_RECORDED: "현재 버전은 이미 승인됐거나 이 초안에 반려가 기록돼 있습니다.",
    PROPOSAL_REQUIRED: "담당자가 수정안 필수 항목을 먼저 저장해 주세요.",
    GCP_TEAM_MEMBERSHIP_REQUIRED: "GCP 팀원 계정을 연결한 후 검토할 수 있습니다.",
    AUTHENTICATION_REQUIRED: "로그인 후 다시 시도해 주세요.",
    STALE_VERSION:
      "다른 변경이 먼저 저장되었습니다. 최신 내용을 다시 불러왔습니다. 검토 후 다시 요청해 주세요.",
    CITATION_NOT_IN_RETRIEVAL: "현재 검색한 자료에 없는 인용 ID입니다.",
    MODEL_NOT_CONFIGURED:
      "실제 생성 모델 연결 전입니다. 담당자가 검토한 수정안을 직접 등록할 수 있습니다.",
    PROJECT_CONDITIONS_REQUIRED: "프로젝트 환경의 추가 질문부터 확인해 주세요.",
  };
  return async function api(path, data) {
    if (showcase) {
      if (data)
        throw Error(
          "화면 미리보기입니다. 실제 업무 저장·검사·승인은 연결 전입니다.",
        );
      return structuredClone(
        path === "/projects"
          ? [
              {
                id: showcaseData.id,
                name: showcaseData.name,
                version: showcaseData.version,
              },
            ]
          : showcaseData,
      );
    }
    const response = await fetchImpl("/api/workflow" + path, {
      credentials: "same-origin",
      headers: data
        ? {
            "Content-Type": "application/json",
            "X-SecuBridge-Request": "1",
          }
        : {},
      ...(data ? { method: "POST", body: JSON.stringify(data) } : {}),
    });
    let body;
    try {
      body = await response.json();
    } catch {
      throw Error("업무 API에 연결할 수 없습니다.");
    }
    if (!response.ok) {
      const error = Error(
        errors[body.code] ||
          `저장하지 못했습니다 (${body.code || response.status}).`,
      );
      error.code = body.code;
      throw error;
    }
    return body;
  };
}
