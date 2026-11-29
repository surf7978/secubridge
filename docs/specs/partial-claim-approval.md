# 반려 주장 제거 후 재검증 (RF-04)

## Why
- SUB-01 진단(2026-11-12)에서 거절 4건 모두 검색은 맞았고, 수정 1회 뒤에도 일부 주장 때문에 초안 전체가 버려졌다(`verification_failed`·`DRAFT_UNCHANGED`).
- 통과 가능한 주장(예: MyBatis `#` 바인딩, JSTL 출력)까지 사라져 과잉 거절이 늘었다.

## Goal
- 수정 후에도 반려된 초안에서 검증기가 **주장 번호로 지적한 주장만** 빼고 1회 재검증한다.
- 사전 등록: [`evals/results/refusal_fix_20261112/PREREGISTER.md`](../../evals/results/refusal_fix_20261112/PREREGISTER.md).
- 검색·모델·프롬프트·응답 스키마·DB는 바꾸지 않는다.

## What
- 대상 지적: `unsupported_claim`, `citation_mismatch`, `scope_mismatch`, `unverified_code_claim` 중 `claim_number`가 있는 것. `missing_requirement`만 있으면 빼지 않는다.
- 수정 한도(`MAX_VERIFICATION_REVISIONS = 1`)를 다 쓴 뒤 반려되거나, 수정본이 직전과 같은 주장(`DRAFT_UNCHANGED`)이면 직전 검증 지적으로 제거한다.
- 남은 주장이 1개 이상이면 재검증 1회. 통과하면 승인 대기, 실패하면 `verification_failed`. 제거는 실행당 1회만 한다.
- 남은 주장이 없거나 지적 번호가 없으면 기존 사유(`verification_failed` 또는 `DRAFT_UNCHANGED`)로 거절한다.
- 상태에 `claims_pruned`, `draft_unchanged`, `pruned_claim_count`를 둔다. API 응답 계약은 그대로다.

## How
- `backend/graph/answer_flow.py`의 `prune_rejected_claims` 노드와 `route_revision`·`route_prune`. 같은 초안은 다시 검증하지 않는다.
- 모델 호출은 실행당 최대 1회(재검증) 늘어난다.

## AC
- GIVEN 수정 후 2번 주장만 반려, WHEN 재검증 통과, THEN 1번 주장만으로 승인 대기, 인용도 1번 주장 것만 남는다.
- GIVEN 제거 후 재검증 실패, THEN `verification_failed`, 두 번째 제거 없음.
- GIVEN 같은 초안 반복 + 2번 주장 지적, THEN 검증 추가 1회 후 승인 대기.
- GIVEN 모든 주장 지적, THEN 추가 검증 없이 원래 사유로 거절.
- GIVEN `missing_requirement`만 지적, THEN 기존처럼 `verification_failed`.
- 검사: `tests/test_partial_claim_approval.py`(모의 어댑터, 유료 API 미접속).
