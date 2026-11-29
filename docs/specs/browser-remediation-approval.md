# 브라우저 조치 초안 검토·승인

## Why
- **페르소나**: FastAPI 조치 초안의 내용을 확인하고 승인·반려하는 프로젝트 검토자.
- **상황**: 백엔드 그래프는 `pending_approval`에서 멈추고, 실행 ID와 초안 ID를 받아 승인 API를 호출한다.
- **문제**: 브라우저에서 초안을 시작하고 결과를 살펴본 뒤 승인·반려하는 화면이 없다.
- **측정 지표**: 한 화면에서 초안 제출, 대기 초안 검토, 승인·반려 응답 확인까지 수행한다.

## Goal
- **성공 기준**: 기존 remediation API를 이용해 초안을 제출하고 응답의 실행 ID·초안 ID·근거를 보여준다. 대기 상태일 때만 승인·반려할 수 있다. 토큰은 메모리에만 두며 서버의 프로젝트·검토자 권한 검사를 그대로 적용한다.
- **Out of Scope**: 승인 대기 목록 조회, 계정 로그인과 FastAPI JWT 발급/교환, 토큰 발급·저장, 새 승인 정책이나 데이터베이스 변경.

## What
**Happy Path**
1. 검토자가 remediation API Bearer 토큰과 프로젝트 ID를 입력한다.
2. 이미 받은 `pending_approval` JSON 응답을 가져오거나 이 화면에서 새 지적사항을 제출한다.
3. 응답의 초안 주장·근거와 실행 ID·초안 ID를 안전하게 표시한다.
4. 검토자가 승인 또는 반려를 선택하고 `POST /v1/remediation/answer/{execution_id}/approval`을 호출한다.
5. 최종 `approved` 또는 `rejected` 상태를 표시한다.

**Edge Cases**
| 상황 | 처리 |
|---|---|
| 토큰 없음·만료 | 호출하지 않고 입력 안내 또는 401 오류 표시 |
| 사용자에게 `project_reviewer` 역할 없음 | API의 403을 그대로 안내 |
| 프로젝트 접근 불가·초안 불일치·이미 결정됨 | API 오류 코드를 해석해 오류로 표시하며 승인 성공 처리 금지 |
| 응답이 pending이 아님 또는 ID 누락 | 검토 버튼을 표시하지 않음 |
| 중복 클릭 | 요청 중 버튼 비활성화 |
| HTML이 포함된 초안 문구 | `textContent`로 출력 |
| Demo 모드 | 서버가 거절하면 데모 결과를 승인 가능한 것으로 표시하지 않음 |

## How
- FastAPI 페이지 `GET /approval`, 자산 `/demo/assets/remediation-approval.{css,js}`.
- API 계약: `POST /v1/remediation/answer` 요청은 `project_id`, `task`, `finding_text`, `code_snippet`, `code_analysis_required`; 승인 요청은 `project_id`, 응답의 `draft_id`, `approved` 불리언.
- 두 호출 모두 `Authorization: Bearer <token>`을 사용한다. 검토자 ID는 클라이언트에서 보내지 않고 서버 인증 principal에서 결정한다.
- 같은 FastAPI origin으로 요청해 CORS 우회 프록시를 만들지 않는다. 토큰을 localStorage·sessionStorage·URL·로그에 저장하지 않는다.
- 기존 `backend.main` auth, role, project scope, pending graph 상태 검사를 바꾸지 않는다.
- `docs/specs` 형식의 AC를 바탕으로 API 계약 테스트와 브라우저 핵심 흐름을 확인한다.

## AC (Given-When-Then)
- **AC-01**: GIVEN 유효한 검토자 토큰과 지적사항 WHEN 초안 생성 THEN pending 응답과 실행 ID·초안 ID·근거가 표시된다.
- **AC-02**: GIVEN pending 초안 WHEN 승인/반려 선택 THEN 해당 실행 ID·초안 ID와 명시적 불리언으로 기존 API를 호출한다.
- **AC-03**: GIVEN 401·403·409·503 응답 WHEN API 요청 실패 THEN 오류를 표시하고 상태를 approved/rejected로 바꾸지 않는다.
- **AC-04**: GIVEN 토큰 입력 WHEN 페이지 새로고침 THEN 토큰은 복원되지 않는다.
- **AC-05**: GIVEN HTML 문자열을 포함하는 주장 WHEN 초안 표시 THEN 문자열이 실행되지 않고 텍스트로만 보인다.
- **AC-06**: GIVEN API 응답이 pending이 아님 WHEN 화면 렌더 THEN 승인·반려 조작이 비활성 상태다.
- **AC-07**: GIVEN 실제 pending 응답 JSON WHEN 기존 결과 불러오기 THEN 실행 ID·초안 ID·근거를 표시하고 승인·반려를 허용한다.
- **AC-08**: GIVEN 잘못된 JSON 또는 demo 응답 WHEN 기존 결과 불러오기 THEN 검토 버튼을 표시하지 않고 오류를 알린다.
