# Spec — LangGraph 조치 지원 워크플로

상태: **구현 기준 초안**. 공개 API와 인증·저장소 연결은 별도 Spec의 범위다.

## Why

- **페르소나**: 공공기관 SI 개발자와 보안·품질 담당자.
- **상황**: 보안약점 지적사항을 공식 근거에 연결하고 수정·재검사 초안을 검토한다.
- **문제**: 그래프 조립부가 TODO라 분기·재검색 상한·Deep Agent 토글·승인 중단을 한 흐름에서 실행할 수 없다.
- **측정 지표**: 검색 횟수, Deep Agent 호출 횟수, 검증 결과, 승인 전/후 저장 여부를 상태 전이로 확인한다. 답변 품질 점수는 별도 평가 Spec에서 측정한다.

## Goal

- **해결 목표**: 입력된 작업 유형에 맞춰 근거 검색·평가·최대 2회 재검색·역할별 답변·검증·담당자 승인 중단을 실행하는 컴파일된 LangGraph를 제공한다.
- **성공 기준**:
  - `map_standard`, `fix_plan`, `recheck_items`만 해당 역할 노드로 라우팅한다.
  - Deep Agent는 서버 runtime context가 명시적으로 ON이고 `fix_plan`이며 근거가 충분할 때만 실행한다. 기본은 OFF다.
  - 근거 재검색은 최초 검색 외 최대 2회, 답변 수정·재검증은 최대 1회다.
  - 검증되지 않은 답변은 승인 interrupt와 승인 저장 경로에 도달하지 않는다.
  - 승인 전에는 승인 이력 기록 콜백을 호출하지 않는다.
- **Out of Scope**: FastAPI endpoint, 인증/JWT, PostgreSQL 연결 수명주기, 검색 인덱스 생성, UI, 자동 코드 수정·실행, 공식 품질 점수 산출.

## What

**Happy Path**
1. Supervisor가 `task`를 확인하고 요청마다 대화·검증·분석 상태를 초기화한다.
2. 공통 검색기가 후보 근거를 찾고 주입된 근거 평가기가 충분성을 판정한다.
3. 부족하면 질의를 다시 작성하고 같은 검색기를 최대 2회 더 실행한다. 계속 부족하면 `no_result`로 끝낸다.
4. `map_standard`는 기준 매핑 역할 노드, `fix_plan`은 조치 계획 역할 노드, `recheck_items`는 재검사 역할 노드로 보낸다.
5. `fix_plan`에서만 server runtime의 `deep_agent_enabled=True`이면 공통 조치 계획 작성 전에 Deep Agent 분석 노드를 실행한다. 분석 실패·폴백은 답변 노드 결과와 별도 상태로 보존한다.
6. 공통 검증기가 초안을 확인한다. 첫 검증 실패는 고정된 근거로 한 번만 수정한다. 재검증도 실패하면 `no_result`로 끝낸다.
7. 검증 통과 초안은 `interrupt()`로 담당자에게 제시한다. 승인 응답이 초안 ID와 일치할 때만 승인 이력 콜백을 호출한다.

**Edge Cases**

| # | 상황 | 처리 방식 |
|---|---|---|
| EC-01 | 알 수 없는 `task` | 검색·모델 호출 없이 `no_result` |
| EC-02 | 검색 결과 없음 또는 근거 부족 | 근거 평가 결과를 따라 최대 2회 재검색 후 `no_result` |
| EC-03 | Deep Agent OFF, 비대상 작업, 근거 부족 | Deep Agent 호출 0회, 기존 역할 경로 유지 |
| EC-04 | Deep Agent 실패·예산 초과·데모 | 부분 분석 메모를 버리고 상태를 남긴 뒤 공통 조치 계획 작성기로 진행 |
| EC-05 | 답변 검증 실패 | 같은 retrieval snapshot으로 답변만 한 번 수정·재검증 |
| EC-06 | 재검증 실패 | 검증기가 번호로 지적한 주장만 빼고 1회 재검증([RF-04](partial-claim-approval.md)). 남는 주장이 없거나 다시 실패하면 `verification_failed`와 `no_result`; interrupt·저장 없음 |
| EC-07 | 승인 거절 또는 초안 ID 불일치 | 승인 저장 없음; 거절 또는 잘못된 결정 상태로 종료 |
| EC-08 | 체크포인터 없음 | 그래프 생성 실패. interrupt를 재개할 수 없는 설정을 허용하지 않음 |
| EC-09 | 검증기 `reason`이 1,200자를 초과해 출력 계약을 위반 | `VERIFIER_OUTPUT_INVALID`와 `no_result`로 종료; 초안 수정·승인 경로는 실행하지 않음 |

## How

- G4 조치·재검사 SDK에는 `ToolStrategy(RemediationRecheckReview, handle_errors=False)`로 응답 형식을 지정한다. `structured_response`를 검증하며 형식 오류를 자동 재호출로 감추지 않는다. 후보 밖 인용·미열람 인용·코드 없는 실제 수정 주장의 거절은 유지한다.
- 실제 공급자 요청 상한은 14회다. 분류 1 + 채점 3 + 재작성 2 + 기준 분석 1 + 도구 분석 3 + 작성·검증·수정·재검증 4를 포함한다. G4 도구 분석은 전체 남은 예산에서 마지막 4회를 제외한 범위만 사용한다. 이는 항상 14회 실행한다는 뜻이 아니다.
- 기존 동일 질의의 재검색 차단, 동일 초안의 재검증 차단, 답변 수정 시 전문 분석 결과 재사용을 유지한다. 달라진 근거의 재채점과 유효한 재검색은 줄이지 않는다. 팀 검증 프롬프트와 검증 사유 1,200자 보존 상한은 변경하지 않는다.
- 그래프는 `backend/graph/state.py`의 `AgentState`와 `backend/graph/build.py`의 `build_graph(retriever=None, checkpointer=None, ...)`로 제공한다.
- 검색기·근거 평가기·질의 재작성기·역할 에이전트·검증기·승인 저장기는 생성자에 주입한다. 누락된 업무 구성요소는 호출 시 `ComponentNotConfigured`를 낸다.
- 기본 검색기는 기존 `backend.rag.retrieve.retrieve`다. raw corpus hit은 Deep Agent가 읽을 수 있는 `RetrievalHit` 계약으로 바꾸며, manifest에 원문 해시가 없으면 억지 값을 채우지 않고 거절한다.
- 모든 모델 요청은 `backend/services/llm.py` 경계에 둔다. 그래프는 프롬프트 본문·코드·청크 원문을 Langfuse metadata에 기록하지 않으며, 검색 후보 스냅샷의 SHA-256 `retrieval_hash`만 허용 목록 검증 후 metadata에 기록한다. 실제 LLM 생성 입력·출력 원문은 generation observation의 input/output에 기록한다.
- 체크포인터는 필수다. 로컬에는 `MemorySaver`, 서비스에는 호출자가 관리하는 PostgreSQL checkpointer를 주입한다. 승인 이력 저장은 호출자가 제공한 콜백에만 위임한다.
- 호출자는 인증된 서버 `Scope`와 실행마다 새로 만든 `execution_id`를 `backend.graph.checkpointing.checkpoint_config(scope, execution_id)`에 넘겨 `config`로 사용한다. 해당 키는 교차 사용자 격리를 위한 것이며, 같은 실행의 interrupt 재개에만 재사용한다. 새 요청은 새 `execution_id`를 쓴다. `deep_agent_enabled`도 클라이언트 본문이 아니라 서버 runtime context에서 지정하며 생략·오류 시 OFF다.
- `retrieval_hash`는 정규 직렬화한 manifest hash, 검색 `top_k`, 후보 ID·순위·점수·검색 방법, 본문 SHA-256 및 인용 메타데이터로 계산한다. 프롬프트·코드·청크 본문은 해시에 직접 포함하지 않고, 해시만 trace metadata로 보낸다.
- 승인 결정은 `ApprovalDecision` 계약의 엄격한 boolean과 현재 `draft_id`를 함께 검사한다.
- 공통 검증기 출력의 `reason`은 필수 문자열이며 최대 1,200자다. 프롬프트는 간결한 사유(최대 300자)를 요청한다. 1,200자 안내는 실측에서 `VERIFIER_OUTPUT_INVALID`와 탈락을 늘려 쓰지 않는다. 검증 사유의 출력 계약, 체크포인트 저장, 수정 작성기에 전달하는 피드백은 모두 최대 1,200자로 통일한다. 계약 초과는 원문을 로그에 남기지 않고 `VERIFIER_OUTPUT_INVALID`로 `no_result` 처리한다.

- 검증기는 각 주장이 인용 근거로 직접 뒷받침되는지와 과제에 답하는지를 판단한다. 기준을 나눠 점검하고 실패 기준·주장 번호를 지목하던 지침은 실제 모델(`openai/gpt-4o-mini`)에서 정상 초안까지 탈락시켜 임시로 되돌렸다(11/05 측정). 다시 넣으려면 실제 모델 측정이 먼저다. 이 규칙은 모델 지침이며 코드가 설명문을 해석해 판정을 바꾸지 않는다.

## AC

- **AC-01 · task 라우팅**: 유효한 task 각각은 해당 역할 노드 하나만 호출하고, 미지원 task는 검색 전에 종료한다.
- **AC-02 · 재검색 상한**: 근거 부족 상태가 계속되면 retrieve 호출 총합은 정확히 3회를 넘지 않는다.
- **AC-03 · Deep Agent 토글**: OFF·비대상 task·근거 부족이면 Deep Agent 호출이 0회이고, ON `fix_plan`만 분석 노드에 도달한다.
- **AC-04 · 공통 작성기·검증기**: 같은 task의 ON/OFF는 동일 역할 작성기와 검증기를 사용한다.
- **AC-05 · 검증 수정 상한**: 검증은 최대 2회, 수정 작성은 최대 1회이며 검색 근거 hash는 바뀌지 않는다. 검증기가 기존 진단 형식으로 거절한 경우, 검증된 진단과 번호가 가리키는 이전 주장 목록을 동일 작성기에 전달한다. 작성기는 현재 후보 본문을 대조해 문제가 있는 주장을 수정하거나 제거하고, 요청에서 빠진 내용은 근거가 뒷받침하는 범위에서 보완한다. 사용 가능한 진단이 없으면 기존 사유로 처리한다. 수정본이 같거나 재검증을 통과하지 못하면 기존 종료 조건을 적용한다.
- **AC-06 · 승인 interrupt**: 검증 실패는 interrupt에 도달하지 않고, 통과 초안만 checkpointer에 저장된 뒤 중단된다.
- **AC-07 · 승인 저장**: 올바른 초안 ID의 boolean 승인 이후에만 approval recorder가 한 번 호출된다.
- **AC-08 · 사용자 범위**: checkpoint thread ID는 호출자가 인증된 `Scope`와 요청 thread를 조합해 만든 키를 사용한다.
- **AC-09 · 검증기 출력 길이**: 500자를 넘고 1,200자 이하인 `reason`은 구조화 계약을 통과하며 체크포인트 저장·수정 피드백·최종 실패 사유에서도 1,200자까지 보존한다. 1,200자를 넘으면 모델 출력 원문이나 예외가 노출되지 않고 `VERIFIER_OUTPUT_INVALID`/`no_result`로 끝나며 수정·승인 노드는 호출되지 않는다.
- **AC-10 · 판정과 설명**: 기존 valid/reason 형식과 1,200자 한도는 유지한다. 모의 모델로 실제 지시문·질문·코드·인용 근거·초안 전달과 통과/근거 실패/요청 미충족 결과 보존을 검사한다. 실패 기준·주장 번호·일치 규칙 지시는 실제 모델 측정 전까지 프롬프트에 넣지 않는다.


## 같은 실행의 초안·판정·오류 추적 (2026-11-04)
### Why
실제 no_result 실행의 판정 사유가 Langfuse에서 비활성화되어 DB 체크포인트로 별도 확인했다.
### Goal
한 실행의 작성·수정 초안, 판정 사유, 오류 출처를 같은 trace와 execution_id로 연결한다. 모델의 판정 정확도 개선은 이 PR의 완료 주장이 아니다.
### What
단일·멀티 공통 노드에서 초안 해시·코드 존재/길이/해시를 기록한다. 검토 내용은 명시적으로 허용한 경우에만 기록한다.
### How
LANGFUSE_CAPTURE_WORKFLOW_REVIEW=0이 기본이다. 승인된 합성·공개 시험에만 1로 켜며 초안과 판정 사유를 observation output에 기록한다. 질문·코드·코퍼스 원문·키는 추가 기록하지 않고 기존 generation 원문 설정은 유지한다. 실제 민감 업무에는 검토 원문 기록을 켜지 않는다.
공통 출력 오류 진단은 원문 없이 스키마·위반 필드·실제 자료형·규칙·코드 위치를 같은 trace에 기록한다. 원문 정책은 유지하며 진단 항목이 64개를 넘으면 전체/생략 개수를 명시한다.
### AC
- Given 기록 OFF, When 공통 노드 실행, Then 원문 초안·판정 사유는 추가 내보내지 않고 식별자와 해시를 유지한다.
- Given 합성 시험의 기록 ON, When 초안 작성·판정·수정, Then 같은 execution_id/trace의 노드 output에서 서로 대조 가능하다.
- Given 출력 형식 오류, When 예외 변환, Then 원래 위반과 출처가 별도 진단으로 보존되고 기존 실패 처리는 유지된다.
