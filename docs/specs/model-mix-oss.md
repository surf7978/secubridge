# 역할별 모델 혼합: 채점 4.1-mini + 나머지 gpt-oss-120b (model mix oss)

## Why
- 페르소나: 업무 화면에서 "연결된 모델로 수정안 작성"을 누르는 개발보안 담당자.
- 문제: 수정안 작성(fix_plan)이 운영 구성(모든 역할 gpt-4.1-mini)으로 중앙 28.2초, p90 31.4초 걸린다(v3 50×5, d27b).
- 측정 지표: v3 정답 근거·과잉 거절·답변 위험·오류(`evals/results/score_graph_v3.py`)와 fix_plan 답변 시간.

## Goal
- `모델속도선별_20261117/결과.md`의 d37 구성을 서비스 설정으로 재현한다. d37(비공식, 50×3)은 정답 근거 중앙 24, 과잉 거절 0, 답변 위험 0, 오류 0, fix_plan 답변 중앙 13.9초·p90 18.5초였다.
- 모델 설정은 환경변수로만 바꾼다. 설정이 없으면 지금과 똑같이 동작한다(기본값 변경 없음).
- Out of Scope: 미리 생성, 진행 표시, 검색 변경, 평가 전용 deep agent 노드(`deep_agent_eval_nodes.py`, 운영에서 꺼짐).

## What
- Happy Path
  1. `OPENROUTER_CHAT_MODEL=openai/gpt-oss-120b`, `OPENROUTER_EVIDENCE_MODEL=openai/gpt-4.1-mini`이면 근거 채점만 4.1-mini, 나머지 역할은 gpt-oss로 호출한다.
  2. `OPENROUTER_MODEL_PROFILES`(JSON)에 gpt-oss 설정이 있으면 그 모델 호출에 다음을 적용한다.
     - 공급자 순서와 fallback: Cerebras → Groq → Nebius → Crusoe만 사용, 요청 기능 지원 공급자로 제한
     - 추론 effort: 기본 low, 작성기 역할(`fix_plan`, `map_standard`, `recheck_items`)만 medium
     - 출력 한도 2배
     - 구조화 출력 json_schema
  3. 작성기 지시에 따옴표 규칙을 넣는다. 큰따옴표는 인용 청크를 글자 그대로 옮길 때만 쓴다.
- Edge Case
  - 설정 JSON이 잘못됐거나 허용하지 않는 키·값이 있으면 `OPENROUTER_MODEL_PROFILES_INVALID`로 실패한다(조용히 무시하지 않음).
  - 설정과 관계없이 OpenRouter 공급자 조건에는 항상 `zdr: true`를 넣는다.
  - 설정에 없는 모델(채점 4.1-mini 등)은 지금과 같다: function_calling, `allow_fallbacks: false`, 출력 한도 그대로.

## How
- `backend/services/llm.py`
  - `create_chat_model`의 역할별 모델 환경변수에 `evidence → OPENROUTER_EVIDENCE_MODEL`을 추가한다.
  - `model_profile(model_id)`와 `structured_output_method(model_id)`를 추가한다.
  - 프로필 키: `provider`(`order`, `only`, `allow_fallbacks`, `require_parameters`만 허용), `reasoning`(`effort`: low·medium·high), `role_reasoning`(역할별 `reasoning`), `max_tokens_multiplier`(1~4), `structured_output`(`function_calling`·`json_schema`).
- `backend/graph/llm_adapters.py`: `_invoke_structured`가 `structured_output_method(model_id)`를 쓴다. `_ROLE_PROMPTS` 지시에 따옴표 규칙을 붙인다.
- `scripts/deploy_cloud_run.py`: 위 환경변수를 LIVE_ENV에 넣는다. JSON에 쉼표가 있으므로 `--update-env-vars`의 구분자를 `^##^`로 바꾼다.

## AC
- Given 프로필 없음, When `create_chat_model`, Then 지금과 같은 `extra_body`(zdr, allow_fallbacks false)와 max_tokens를 쓰고 `structured_output_method`는 function_calling이다.
- Given gpt-oss 프로필, When 역할 `fix_plan`, Then reasoning effort medium, 다른 역할은 low이고, max_tokens는 2배, 공급자 조건에 order·only·allow_fallbacks·require_parameters·zdr가 들어간다.
- Given `OPENROUTER_EVIDENCE_MODEL`, When 역할 `evidence`, Then 그 모델로 호출하고 프로필이 없으면 function_calling이다.
- Given 프로필에 `zdr: false`나 알 수 없는 키, When `create_chat_model`, Then `OPENROUTER_MODEL_PROFILES_INVALID`.
- Given 작성기 역할, When 시스템 지시 구성, Then 따옴표 규칙이 들어간다.
- Given 배포 명령 생성, When live, Then 환경변수가 `^##^` 구분자로 전달되고 JSON이 깨지지 않는다.
