# LLM 호출 최소 구현 (`backend/services/llm.py`의 `complete`)
## Why
AGENTS.md는 LLM 호출을 `backend/services/llm.py`에서만 하라고 정했지만 파일이 TODO뿐이다. D3 API 리랭킹 실험(사전 등록 #4)과 D4 그래프가 같은 입구를 쓰려면 실제 호출 한 가지 경로가 먼저 있어야 한다.
## Goal
- OpenRouter 한 경로로 chat completion을 한 번 부르고 text·model·토큰·비용·지연·시도 횟수를 돌려준다.
- 일시 오류만 다시 시도하고 총 시도는 3회를 넘지 않는다(조당 30달러 한도).
- Deep Agents와 공통 답변 작성기가 공유할 LangChain ChatModel을 같은 OpenRouter 모델 설정에서 만든다. 도구 호출·구조화 출력 계약을 보존한다.
- `LLMRunUsage` 인스턴스를 ChatModel callback과 `complete(run_usage=...)`에 함께 연결하면 실행별 모델 요청을 세고, 각 시도의 공급자 사용량·비용·지연 또는 오류 종류를 본문 없이 기록한다.
- Langfuse에는 전체 `complete()` 구간, 공급자 요청 시도별 generation, 재시도 대기 구간을 별도 observation으로 남기고 각 observation의 `Duration`을 확인할 수 있어야 한다.
- 실제 모델 호출에 전달한 messages와 반환된 모델 메시지를 모든 generation observation에 저장한다. 실제 코드·보안 질문, 검색 문맥 및 재시도별 입력도 포함한다.
- Out of Scope: 데모 모드 재생(입력 해시 녹화·추출형 답변), `response_model` 검증, 스트리밍, 다른 제공자. 이후 Spec에서 다룬다.
## What
Happy Path: `complete(messages, model=...)` → OpenRouter 호출 → `{"text", "model", "prompt_tokens", "completion_tokens", "cost_usd", "latency_s", "attempts"}`. Agent 경로는 `create_chat_model()` → LangChain `ChatOpenAI` → OpenRouter를 사용하고 `bind_tools()` 및 `with_structured_output()`을 유지한다. 두 Agent 역할은 `OPENROUTER_CHAT_MODEL` 하나를 공유한다. Langfuse trace에는 전체 호출 span, 요청 시도마다 generation observation, 재시도 대기마다 span을 연결한다.

| # | 상황 | 처리 방식 |
|---|---|---|
| EC-01 | `DEMO_MODE=1`(기본값) | 실제 호출 없이 `RuntimeError("DEMO_MODE_REPLAY_NOT_IMPLEMENTED")`. 키 없는 평가자 환경에서 몰래 과금되지 않게 한다 |
| EC-02 | `OPENROUTER_API_KEY` 없음 | `RuntimeError("OPENROUTER_API_KEY_REQUIRED")` |
| EC-03 | 연결 오류·타임아웃·429·5xx | 1초, 2초 쉬고 다시 시도. 3번째도 실패하면 원래 예외를 그대로 올린다 |
| EC-04 | 인증 오류·400·공급자 크레딧/예산 초과 402 등 그 밖의 오류 | 다시 시도하지 않고 원래 예외를 바로 올린다 |
| EC-05 | 응답에 비용 또는 토큰 정보가 없음 | 공급자가 보고하지 않은 필드는 `None`; 단가 추정은 하지 않고 usage 상태를 `partial`로 둔다 |
| EC-06 | `embed(texts, model=...)` (D3 임베딩 비교, 사전 등록 #5·#6) | 같은 클라이언트·재시도 상한으로 OpenRouter `embeddings`를 부르고 `{"vectors"(입력 순서), "model", "prompt_tokens", "cost_usd", "attempts"}`를 돌려준다. 받은 벡터 수가 입력 수와 다르면 `RuntimeError("EMBEDDING_COUNT_MISMATCH")`, `DEMO_MODE=1`이면 EC-01과 같다 |
## How
- `openai` SDK(`requirements.txt`에 이미 있음)를 `base_url=https://openrouter.ai/api/v1`, SDK 자체 재시도 `max_retries=0`으로 만든다. 재시도는 이 파일의 `MAX_RETRIES = 2` 하나로만 센다.
- Deep Agents `0.7.32`, LangChain `1.4.7`/`langchain-core 1.7.3`/`langchain-openai 1.7.3`, LangGraph `1.2.18`/`langgraph-checkpoint-postgres 3.2.0`, OpenAI SDK `3.41.0`을 고정한다. 새 모델 어댑터도 `max_retries=0`으로 두고 `LLMRunUsage` callback이 매 요청 전에 예산을 차감한다.
- `create_chat_model(...)`은 `OPENROUTER_CHAT_MODEL`(모델 ID와 고정 revision)과 `OPENROUTER_API_KEY`를 요구하며 호출 인수로 모델을 덮어쓸 수 없다. `DEMO_MODE=1`에서는 실제 모델을 만들지 않는다.
- `LLMRunUsage(max_attempts=3)`은 그래프 실행 설정에 callback handler로 전달하고, 같은 인스턴스를 `complete(run_usage=...)`에도 넘긴다. provider 요청을 보내기 전에 시도를 세고 상한을 넘으면 `LLM_CALL_BUDGET_EXCEEDED`로 막는다. 실제 ChatModel 재시도는 SDK 내부에서 비활성화한다.
- 여러 예산 callback을 같은 LangChain 모델 실행에 등록하는 경로는 예산 callback들의 사용량 계산을 유지하되 Langfuse generation observation은 유일한 trace owner 하나만 만든다. 같은 prompt/answer의 중복 저장을 막는다.
- callback은 매 실제 시도의 LangChain messages 입력과 callback에서 노출하는 안전한 model/tool/structured-output 옵션, 반환된 모델 메시지/도구 호출을 generation `input`/`output`에 기록하고, 공급자가 보고한 토큰·비용·지연 및 오류 클래스도 보존한다. 미보고 토큰/비용은 0이나 단가 추정값 대신 `None`으로 둔다. 애플리케이션 인증정보와 예외 메시지는 기록하지 않는다.
- `complete()`는 `proj3.llm.complete` span으로 전체 호출을 감싸고 각 HTTP 호출 시도를 `proj3.llm.complete.attempt` generation으로 기록한다. 각 시도에 실제 전달하는 `options`를 입력으로 먼저 저장하고, 응답을 받으면 반환된 선택지의 모델 메시지를 출력으로 저장한다. 재시도 사이의 지수 대기는 `proj3.llm.retry_backoff` span으로 기록한다. 실패한 시도도 요청 입력은 보존하며, 예외 메시지·인증정보는 제외한다.
- 독립 실행 trace의 phase는 기본 `generation_smoke`이며, `complete(..., phase=...)` 또는 `callback_handler(phase=...)`로 계약에 등록된 phase를 지정할 수 있다. 부모 trace가 있으면 그 부모의 실행 식별 메타데이터를 사용한다.
- LangChain ChatModel callback도 공급자 요청마다 generation observation 하나를 열고 `on_chat_model_start`에서 messages와 안전 allowlist된 callback invocation 옵션, `on_llm_end`에서 반환된 ChatGeneration 메시지를 기록한 뒤 닫는다. API 키 등 비허용 invocation 값은 가져오지 않는다. 활성 부모 observation이 있으면 같은 trace의 자식으로 연결한다. `ChatOpenAI` 재시도는 비활성화되어 각 callback 요청은 실제 공급자 요청 하나를 뜻한다.
- Observation의 시작·종료 시각과 `Duration`은 Langfuse SDK 수명주기에서 계산한다. `latency_s` 또는 `duration_ms` metadata를 중복 시간으로 추가하지 않는다. Langfuse 입출력 저장은 명시적인 generation 관측에서만 수행한다. 별도 hidden reasoning 필드, API 키/인증 헤더, 예외 메시지는 저장하지 않는다.
- 최상위 `complete()`는 종료 후 flush를 요청한다. 이미 부모 trace 안에서 호출되면 부모 실행이 최종 flush를 담당한다. LangChain callback은 부모가 없을 때 비대기 flush를 요청한다.
- 비용은 OpenRouter의 usage 보고(`extra_body={"usage": {"include": True}}`의 `usage.cost`)를 읽는다.
- `record_usage_to_observation()`은 호출자가 연 Langfuse observation에 집계 사용량만 선택적으로 붙인다. generation 요청별 기록은 별도 attempt observation에서 처리한다.
- 키는 환경 변수로만 받고 로그·반환값에 넣지 않는다. 클라이언트는 프로세스당 한 번 만든다.
## AC
| Given | When | Then |
|---|---|---|
| `DEMO_MODE=True` | `complete` 호출 | `DEMO_MODE_REPLAY_NOT_IMPLEMENTED`, 네트워크 호출 없음 |
| 키 환경 변수 없음 | 클라이언트 생성 | `OPENROUTER_API_KEY_REQUIRED` |
| 가짜 클라이언트가 정상 응답 | `complete` 호출 | text·model·토큰·보고 비용·`attempts == 1` |
| 연결 오류 2번 뒤 성공 | `complete` 호출 | `attempts == 3`, 호출 3회 |
| 연결 오류가 계속됨 | `complete` 호출 | 호출 정확히 3회 뒤 예외 (상한을 5로 바꾸면 이 테스트가 실패함을 확인) |
| 가짜 공급자가 429 `RateLimitError`를 계속 반환 | `complete` 호출 | 정확히 3회 호출한 뒤 같은 예외를 올리고, trace에는 `error_type`·HTTP 429만 기록하며 공급자 오류 본문은 기록하지 않음 |
| 가짜 공급자가 매 시도마다 `APITimeoutError`를 발생 | `complete` 호출 | 정확히 3회 호출한 뒤 같은 예외를 올리고, trace에 오류 본문 없음 |
| 가짜 공급자가 크레딧/예산 초과 402 `APIStatusError`를 반환 | `complete` 호출 | 재시도 없이 1회 호출 후 같은 예외를 올리고, trace에는 HTTP 402와 오류 유형만 기록 |
| 첫 두 요청이 일시 오류, 세 번째 성공 | `complete` 호출 후 Langfuse trace 확인 | 부모 span 하나, generation observation 3개(시도별 `error`, `error`, `success`), 재시도 대기 span 2개가 있으며 각 항목의 SDK `Duration`을 확인할 수 있음 |
| 실제 모델 입력/출력 | `complete` 한 번 성공 후 Langfuse trace 확인 | 해당 generation의 `input`에 전달된 model/messages/옵션이, `output`에 응답 choice 메시지가 원문 그대로 있으며 application credentials는 없음 |
| 재시도와 실제 입력/출력 | 첫 시도 실패 후 다음 시도 성공 | 실패와 성공 generation 양쪽에 입력이 있으며, 출력은 성공 응답에만 있음 |
| LangChain tool/structured output 요청 | ChatModel callback을 사용하는 모델 호출 | `input`에 실제 messages 및 callback에서 제공한 allowlist된 tool/structured-output 옵션이, `output`에 assistant 메시지/tool call이 기록됨 |
| 여러 예산 callback 동시 등록 | Deep Agent 평가에서 batch/arm/run 예산 callback 동시 적용 | 각 예산 집계는 요청을 세며, trace-enabled callback 하나만 generation observation과 원문을 기록함 |
| generation 요청에서 오류 또는 usage 일부 누락 | Langfuse trace 확인 | 실패 시 입력은 남고 출력은 비어 있으며 예외 메시지 대신 `error_type`, `failure_stage`, `result_status`, `usage_status`와 공급자 보고 usage만 기록 |
| Langfuse 비활성/SDK 오류 | `complete` 또는 ChatModel 호출 | 응답·재시도·업무 예외는 계측 없이 실행한 경우와 동일 |
| 가짜 클라이언트가 순서를 뒤섞어 벡터 반환 | `embed` 호출 | `index` 순서로 정렬된 vectors·토큰·보고 비용 |
| 가짜 클라이언트가 벡터를 하나 덜 돌려줌 | `embed` 호출 | `EMBEDDING_COUNT_MISMATCH` |
| 연결 오류가 계속됨 | `embed` 호출 | 호출 정확히 3회 뒤 예외 |
| `DEMO_MODE=1` 또는 모델 설정/키 누락 | `create_chat_model()` 호출 | 각각 `DEMO_MODE_REPLAY_NOT_IMPLEMENTED`, `OPENROUTER_CHAT_MODEL_REQUIRED`, `OPENROUTER_API_KEY_REQUIRED`; provider 요청 없음 |
| ChatModel 실행이 callback 예산 3회를 소진 | 다음 ChatModel 요청 시작 | 요청을 보내지 않고 `LLM_CALL_BUDGET_EXCEEDED`; 직전 시도 기록은 유지 |
| LangChain 응답에 토큰/비용 정보가 일부 없음 | `LLMRunUsage.snapshot()` 호출 | 실제 보고 값만 합산하고 완전하지 않은 집계 필드는 `None`, `usage_status=partial` |

## 비교 메타데이터 보완 (001 후속)
- Why: 잘못된 값이 비교 기록에 들어가는 것을 막고 공통 호출에서 기록까지 연결한다.
- Goal: complete(comparison_metadata=...)의 선택적 기록 경로와 필드별 검증. 기본 호출·모델·예산·재시도는 유지한다.
- What: 버전·ON/OFF를 호출 span에 기록한다. 입력·응답 본문과 알려지지 않은 키는 기록하지 않는다.
- How: 모델·공급자·종료 사유·버전은 기존 허용 식별자 문자열, max_tokens는 양의 정수, retry_count는 0 이상 정수, ON/OFF는 strict bool이다. None은 미제공으로 건너뛴다.
- 검증 실패는 해당 comparison_metadata 호출 전체를 기록하지 않고 False를 반환한다. 성공 True는 값 검증 결과이며 서버 수신 확인이 아니다.
- complete()는 명시한 비교 정보가 잘못되면 공급자 요청 전에 COMPARISON_METADATA_INVALID로 종료한다. 옵션 생략은 기존 동작이다. 관측 SDK 장애는 업무 응답을 막지 않는다.
- AC: 공통 complete()를 가짜 공급자로 호출하면 버전·ON/OFF가 기록되고 입력 본문은 없다. 잘못된 값은 부분 기록·공급자 호출 없이 거부한다. 기존 재시도·예산·관측 비활성 동작을 유지한다.
- Out of Scope: 후보 비교 실행기 main 반영, FastAPI·데모·검색 변경, 실제 유료 호출, 실제 Langfuse 서버 수신 검증.
