// 수정안 작성 진행 표시. 서버 값은 textContent로만 넣는다(docs/specs/generate-progress.md).
const STAGE_LABELS = {
  queued: "요청 접수",
  starting: "요청 접수",
  retrieving: "근거 검색 중",
  grading: "근거 채점 중",
  multi_agent: "기준 근거 확인·조치 재점검 중",
  drafting: "수정안 작성 중",
  verifying: "인용 검증 중",
  working: "처리 중",
  done: "결과 저장 중",
};

const pages = (c) =>
  c.page_start
    ? c.page_end && c.page_end !== c.page_start
      ? ` (${c.page_start}–${c.page_end}쪽)`
      : ` (${c.page_start}쪽)`
    : "";

export function describeProgress(body, elapsedSeconds) {
  const lines = [
    `${STAGE_LABELS[body?.stage] || "처리 중"} · ${elapsedSeconds}초 경과`,
  ];
  const candidates = Array.isArray(body?.candidates) ? body.candidates : [];
  if (candidates.length) {
    const names = candidates
      .map((c) => `${c.document_title || "문서명 없음"}${pages(c)}`)
      .join(", ");
    lines.push(
      `${body.evidence ? "채택 근거" : "근거 후보"} ${candidates.length}건: ${names}`,
    );
  }
  const e = body?.evidence;
  if (e)
    lines.push(
      `요구사항 판정: 지원 ${e.supported} · 부분 ${e.partial} · 미지원 ${e.unsupported}` +
        (e.sufficient ? "" : " · 근거가 부족해 답하지 않을 수 있습니다"),
    );
  return lines;
}

export function startGenerateProgress({
  api,
  projectId,
  requestId,
  target,
  intervalMs = 1000,
  now = () => Date.now(),
  setTimer = setInterval,
  clearTimer = clearInterval,
}) {
  if (!target) return () => {};
  const started = now();
  let last = { stage: "queued" };
  let inFlight = false;
  let stopped = false;
  const elapsed = () => Math.max(0, Math.round((now() - started) / 1000));
  const paint = (lines) =>
    target.replaceChildren(
      ...lines.map((line) => {
        const p = document.createElement("p");
        p.textContent = line;
        return p;
      }),
    );
  const tick = async () => {
    if (stopped) return;
    paint(describeProgress(last, elapsed()));
    if (inFlight) return;
    inFlight = true;
    try {
      const body = await api(
        `/projects/${encodeURIComponent(projectId)}/actions/generate/progress?request_id=${encodeURIComponent(requestId)}`,
      );
      if (!stopped) {
        last = body;
        paint(describeProgress(last, elapsed()));
      }
    } catch {
      // 진행 조회 실패는 생성 요청에 영향을 주지 않는다. 경과 시간만 계속 표시한다.
    } finally {
      inFlight = false;
    }
  };
  target.hidden = false;
  tick();
  const timer = setTimer(tick, intervalMs);
  return (outcome) => {
    stopped = true;
    clearTimer(timer);
    const lines = describeProgress(last, elapsed());
    lines[0] = `${outcome === "error" ? "응답 확인 필요" : "응답 저장됨"} · ${elapsed()}초`;
    paint(lines);
  };
}
