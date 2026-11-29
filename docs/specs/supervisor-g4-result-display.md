# Supervisor 선택 사유 및 G4 전문 에이전트 오류 표시

## Why

- **페르소나**: SecuBridge 조치 초안을 요청하고 검토하는 개발자·검토자.
- **상황**: Supervisor는 요청 태스크를 선택하고 G4 전문 에이전트는 근거·조치 분석 분기를 수행한다. 현재 선택 이유는 그래프 상태에, 전문 에이전트 오류는 그래프·관측 기록에 있지만 조치 API 응답과 승인 화면에는 전달되지 않는다.
- **문제**: 사용자는 어떤 태스크로 라우팅됐는지, G4 전문 경로가 실패했는지 API 결과 화면에서 구분할 수 없다.
- **측정 지표**: 유효한 Supervisor 결정과 G4 오류 상태가 API 응답 및 로컬·호스팅 승인 화면에 동일하게 표시되고, 비밀·내부 결과 전문은 표시되지 않는지 확인한다.

## Goal

- **해결 목표**: 조치 API가 검증된 Supervisor 결정과 허용 목록의 G4 오류 코드만 반환하고, 승인 결과 화면에서 한국어 설명으로 보여준다.
- **성공 기준**: live 응답에서 유효 결정·G4 오류의 표시율 100%, 허용 목록 밖 값 및 원문 예외·전문 에이전트 메모의 노출 0건, 구 필드만 포함한 응답의 화면 오류 0건.
- **Out of Scope**: 라우팅 정책·프롬프트·에이전트 동작 변경, 모델·검색·코퍼스·기억·승인 로직 변경, 실모델 품질 평가, Vercel/GCP 배포, 기존 승인 호스팅 프록시 동작 변경.

## What

**Happy Path**

1. 인증된 조치 요청의 Supervisor가 `task`와 `reason`을 결정한다.
2. API는 `routing_decision`을 검증된 구조로 live `RemediationResponse`에 포함한다.
3. G4가 실패하면 `multi_agent_status`와 허용 목록 안의 `multi_agent_error_type`을 포함한다.
4. 승인 화면은 Supervisor 결정·사유와 G4 상태·오류를 한국어로 표시한다.

**Edge Cases**

| # | 상황 | 처리 방식 |
|---|---|---|
| EC-01 | Supervisor가 no-route로 종료 | `routing_decision.task=null`과 검증된 사유를 표시한다. |
| EC-02 | 과거·데모 응답에 새 필드가 없음 | 기존 응답처럼 렌더링하고 새 영역은 숨긴다. 데모 경로는 실제 Supervisor 판단으로 표시하지 않는다. |
| EC-03 | 상태에 허용되지 않은 G4 오류 값이 있음 | 공개 응답에서는 오류 코드를 생략한다. 원문 예외나 상태 전체를 반환하지 않는다. |
| EC-04 | G4 상태가 실패·예산 초과·출력 오류 | 한국어 고정 설명과 허용된 코드만 표시한다. 자동 폴백이나 재실행을 유도하지 않는다. |
| EC-05 | reason에 HTML 문자열이 포함됨 | 브라우저에서 텍스트로만 렌더링한다. |

## How

- `RemediationResponse`에 선택 필드 `routing_decision: {task, reason} | null`과 `multi_agent_error_type`을 추가한다. 기존 필드 의미와 API 경로는 유지한다.
- `routing_decision`은 `TaskDecision` 계약(허용 task 또는 null, 1–1200자 reason)에 맞는 값만 반환한다. 내부 상태가 불완전하거나 잘못된 경우 `null`로 둔다.
- `multi_agent_error_type`은 G4의 기존 고정 오류 코드 허용 목록만 반환한다. `multi_agent_memo`, 프롬프트, 원문 청크, 예외 메시지는 응답에 넣지 않는다.
- 데모 모드에서는 두 새 필드를 실제 실행 결과처럼 표시하지 않도록 `null`로 반환한다.
- `backend/ui/remediation-approval.js`와 이에 대응하는 호스팅 자산은 텍스트 DOM API로 표시한다. 호스팅 자산의 기존 `/api/remediation/answer` 프록시 경로는 유지한다.
- 선택 이유는 `Supervisor 선택 태스크`와 `선택 이유`로, G4 상태·오류는 별도 영역으로 한국어 표시한다. 새 필드가 없는 응답은 기존 화면을 그대로 사용한다.
- 변경 전용 Spec·테스트만 추가한다. 평가셋과 운영·공유 DB는 수정하지 않고, 외부 배포나 live 계정 호출은 하지 않는다.

## AC (Given-When-Then)

**AC-01 · 선택 결정 표시**

- GIVEN: live 그래프가 `task=fix_plan` 및 검증된 reason을 반환한다.
- WHEN: 조치 API 응답을 승인 화면에 표시한다.
- THEN: 선택 태스크와 사유를 텍스트로 표시하고 HTML로 실행하지 않는다.

**AC-02 · no-route 결정 표시**

- GIVEN: live Supervisor가 `task=null`과 유효 사유로 no-route를 반환한다.
- WHEN: API 응답을 만든다.
- THEN: `routing_decision`을 보존하고 화면은 태스크 없음 및 사유를 표시한다.

**AC-03 · G4 전문 오류 표시**

- GIVEN: 그래프가 G4 `budget_exceeded` 또는 허용된 오류 코드를 반환한다.
- WHEN: API가 응답을 만들고 화면이 이를 렌더링한다.
- THEN: 허용된 `multi_agent_error_type`과 고정 한국어 오류 설명이 나타나며 내부 메모는 나타나지 않는다.

**AC-04 · 잘못된 내부 오류값 차단**

- GIVEN: 그래프 상태의 G4 오류값이 허용 목록 밖 문자열, 객체 또는 null이 아닌 비문자 값이다.
- WHEN: API 응답을 만든다.
- THEN: 공개 `multi_agent_error_type`은 null이며 응답 생성이 500 오류로 실패하지 않는다.

**AC-05 · 과거 및 데모 응답 호환**

- GIVEN: 이전 응답 또는 데모 응답에 새 필드가 없거나 null이다.
- WHEN: 승인 화면이 이를 렌더링한다.
- THEN: 기존 결과·승인 동작이 유지되고 실제 판단이라고 오인할 새 문구가 표시되지 않는다.
