# 원문 대조 검증 오판 보정 (RF-03)

## Why
- SUB-01 진단(2026-11-12)에서 원문을 거의 그대로 옮긴 주장(문자 2-gram 겹침 0.78–0.79)을 검증기(gpt-4o-mini)가 반려했다.
- 사전 등록·결과: [`evals/results/refusal_fix_20261112/`](../../evals/results/refusal_fix_20261112/README.md). 동결 v2 3회 중앙값, RF-04 위에서 정답 근거 7 → 9, 과잉 거절 17 → 14로 채택.

## What
- 검증기가 반려한 주장 단위 지적 중, 그 주장 문장의 문자 2-gram(공백·문장부호 제외) 70% 이상이 인용 청크 원문에 있으면 그 지적을 뺀다.
- 지적이 있었는데 모두 빠지면 `LEXICAL_SUPPORT_OVERRIDE`로 통과한다. `missing_requirement`는 빼지 않는다. 지적 없이 반려된 경우는 보정하지 않는다.
- 모델 호출·검색·응답 스키마는 바꾸지 않는다.

## How
- `backend/graph/llm_adapters.py`의 `_lexical_support`, `_drop_lexically_supported_issues`, `LEXICAL_SUPPORT_THRESHOLD = 0.7`.
- RF-04([반려 주장 제거 후 재검증](partial-claim-approval.md))와 함께 측정했다. RF-03 단독 효과는 재지 않았다.

## 한계
- 원문 문장을 그대로 옮겼지만 질문과 다른 항목인 주장도 통과시킬 수 있다(측정에서 오답 근거 중앙값 1 → 2, 1건 차라 판단 보류).

## AC
- `tests/test_lexical_support_override.py`: 기준값이 원문 옮김과 무관한 문장을 가름, 원문 옮김 주장만 지적되면 통과, 무관한 주장 지적은 유지, 누락 요구사항이 있으면 보정 안 함, 지적 없는 반려는 그대로.
- 기존 `tests/test_verifier_output_contract.py`의 가짜 초안 문장은 보정에 걸리지 않도록 원문과 다른 문장으로 바꿨다(검사 의도는 같음).
