# 수정안 작성 진행 표시 (generate progress)

## Why
- 페르소나: 공공 SI 개발보안 담당자. 업무 화면 "연결된 모델로 수정안 작성"을 누른다.
- 상황: 운영 기준 응답까지 약 27초(2026-11-17 태그 실측). 그동안 화면에 아무 변화가 없다.
- 문제: 응답이 없는 시간이 길어 동작 여부를 알 수 없고, 다시 누르거나 이탈한다.
- 측정 지표: 버튼을 누른 뒤 화면에 첫 진행 정보와 첫 근거 정보가 보이기까지 걸린 시간.

## Goal
- 버튼 클릭 후 2초 안에 진행 단계, 10초 안에 첫 근거 후보 목록이 화면에 보인다(운영 태그 리비전 실측).
- 그래프 구성, 프롬프트, 최종 응답, 기존 `POST .../actions/generate` 계약은 바뀌지 않는다.
- Out of Scope: 초안 본문 토큰 스트리밍, 전체 응답 시간 단축, 승인·반려 진행 표시, 데모(showcase) 모드.

## What
- Happy Path
  1. 사용자가 수정안 작성을 누르면 화면이 `request_id`로 생성 요청을 보내고, 같은 `request_id`로 진행 조회를 약 1초마다 보낸다.
  2. 진행 조회는 단계(대기 → 근거 검색 → 근거 채점 → 기준 근거·조치 재점검 → 수정안 작성 → 검증 → 완료)와 지금까지 확정된 중간 결과를 돌려준다.
     - 검색 후: 근거 후보 문서명·쪽 범위(최대 5건)
     - 채점 후: 근거 충분 여부, 요구사항별 판정 개수(지원·부분·미지원)
  3. 생성 응답이 오면 조회를 멈추고 기존 화면 갱신을 그대로 한다. 진행 표시는 마지막 상태와 걸린 시간을 남긴다.
- Edge Case
  - 생성 요청이 아직 작업 기록을 만들지 않았으면 `stage=queued`를 돌려준다.
  - 다른 사용자의 `request_id`나 다른 프로젝트는 조회되지 않는다(같은 `queued` 응답, 존재 여부를 드러내지 않음).
  - 진행 조회가 실패해도 생성 요청과 화면 갱신에는 영향이 없다(조회만 멈춤).
  - 근거 본문·청크 ID·요구사항 문장·모델 이유는 내보내지 않는다(문서명·쪽 범위·개수만).

## How
- API: `GET /api/workflow/projects/{project_id}/actions/generate/progress?request_id=...` (기존 `identity`·`engine` 의존성).
  - `wf_graph_operations`에서 (project_id, actor_id, request_id, action='generate')로 `execution_id`를 찾는다. 찾은 값만 인스턴스 메모리에 캐시해 매초 DB 연결을 열지 않는다.
  - `graph.get_state(project_checkpoint_config(Scope(user_id=actor, project_id=project_id), execution_id))`의 values·next로 요약한다. 인스턴스가 달라도 Postgres 체크포인트라 같은 결과다.
  - 응답: `{"stage": str, "done": bool, "candidates": [{"document_title", "page_start", "page_end"}], "evidence": {"sufficient", "supported", "partial", "unsupported"} | null}`.
- 화면: `workflow.mjs`의 `act("generate")`에서만 폴링한다. 표시 영역은 "근거가 연결된 수정안" 카드의 버튼 아래(`aria-live="polite"`), 값은 `textContent`로만 넣는다.
- 제약: LLM 호출 추가 없음. 진행 조회는 그래프 실행 잠금을 잡지 않는다.

## AC
- Given 작업 기록이 없는 request_id, When 진행 조회, Then 200 `{"stage":"queued","done":false}`.
- Given 다른 actor의 작업 기록, When 진행 조회, Then 200 `queued`(체크포인트를 읽지 않음).
- Given 검색까지 끝난 체크포인트, When 진행 조회, Then `stage="grading"`, 후보 문서명 목록, `evidence=null`, 본문·청크 ID 없음.
- Given 채점까지 끝난 체크포인트, When 진행 조회, Then 요구사항 판정 개수 표시.
- Given 승인 대기 상태로 끝난 체크포인트, When 진행 조회, Then `done=true`.
- Given 화면 생성 요청, When 응답 전, Then 같은 request_id로 진행 조회를 보내고 응답 뒤 멈춘다.
