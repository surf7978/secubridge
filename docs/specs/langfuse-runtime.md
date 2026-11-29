# 3차 공통 Langfuse 계측

## Why
팀원들이 같은 코드를 받아 각 로컬 .env만 설정하면 같은 GCP 프로젝트에서 실행 기록을 확인해야 한다.
## 원문 기록 활성화 조건

아래 모든 generation 실제 입출력 기록 설명은 `LANGFUSE_CAPTURE_GENERATION_CONTENT=1`로 명시적으로 활성화한 경우에만 적용한다. 미설정·0·다른 값에서는 generation 원문을 기록하지 않는다. 모델명·사용량·비용·재시도·비교 설정 등 기존 허용 목록의 metadata 관측은 유지한다. 활성화하면 코드·문서·사용자 제공 비밀값도 원문에 포함될 수 있다. 과거 기록과 실제 운영 환경변수는 이 변경으로 수정하지 않는다. 상세 AC: [generation-content-opt-in](generation-content-opt-in.md).

## Goal
HTTP 요청·현재 BM25 검색은 원문 없이 단계·상태·지연·검색 건수를 기록한다. 생성 모델 호출은 실제 입력 messages와 반환 출력을 각 generation observation에 기록한다. 이 입력에는 사용자가 제공한 질문·코드·보안 내용과 검색 문맥이 포함될 수 있다.
LLM generation 계측과 비교 실험의 재현에 필요한 trace 메타데이터 계약을 정한다.
Out of Scope: 실제 LLM/그래프 응답 생성 로직, Langfuse Prompt/Dataset 관리 기능으로의 이식, 검색 알고리즘·평가셋 변경, Cloud Run 재배포·PR 머지. LLM 호출의 안전한 실행 관측은 이 Spec의 계약을 따른다.
## What
- 키와 HTTPS 주소가 있으면 추적하고, 키 없음·비활성화·SDK 오류는 서비스 결과를 바꾸지 않는다.
- HTTP body/query/header와 예외 메시지는 수집하지 않는다. 검색 관측은 질문·문서·코드 원문을 수집하지 않는다. 단, 모델 generation 관측은 실제 모델 요청 messages와 반환 출력 원문을 의도적으로 수집한다. 2차 업무 DTO는 이식하지 않는다.
- /health, /docs, /openapi.json은 제외한다. 나머지 요청은 root span, 검색은 retriever 관측으로 기록한다.
- .env.example의 기존 삭제와 임베딩 추가는 보존한다. 실제 .env·키는 수정하거나 Git에 포함하지 않는다.
## How
- backend/services/langfuse_service.py: lazy dotenv 초기화·제한된 관측 API·장애 격리·단일 flush 작업.
- SDK 5.0.4 / 서버 4.72.0. BASE_URL·PUBLIC_KEY·SECRET_KEY를 모두 요구하고 Cloud로 자동 폴백하지 않는다.
- LANGFUSE_ENABLED=0이면 SDK/파일/네트워크 접근 없이 비활성화. ENVIRONMENT 기본 local.
- proj3. 관측만 내보낸다. 상태/건수/등록된 route 패턴·오류 클래스·유효한 비음수 사용량만 기록한다.
- SDK context에는 실제 예외를 넘기지 않는다. 계측 실패와 비즈니스 예외는 분리한다.
- flush는 동시에 하나만 수행하고 호출자 대기는 최대 3초. HTTP에서는 별도 스레드에서 대기한다.
- 중첩 검색은 외부 요청에서 한 번 flush하고, 독립 검색은 종료 시 flush한다.
- pytest는 기본 비활성화하여 로컬 실제 키가 있어도 외부로 전송하지 않는다.

## 확정 trace 메타데이터 계약 v1

해커톤의 질문별 판단·단계·인용 정보와 manifest의 코퍼스 출처 정보를 참고한다. 해커톤 제출용 `agent_trace.jsonl` 스키마를 Langfuse metadata로 그대로 복사하지 않는다. 한 질문마다 root trace 하나를 만들고, 검색·생성·평가 observation을 그 아래 연결한다. 모든 trace에는 같은 실행의 `run_id`를 넣는다.

| 범위 | 기록 항목 | 필수 조건 | 기록 규칙 |
|---|---|---|---|
| 실행 식별 | `trace_schema_version`, `run_id`, `experiment_id`, `condition_id`, `phase`, `started_at_utc`, `environment` | 모든 실행 | `phase`: `retrieval_baseline`, `generation_smoke`, `model_selection`, `single_agent_baseline`, `multi_agent_eval`, `official_eval` 중 하나. 비교 실험은 사전등록 항목 ID도 연결한다. 시각은 UTC ISO 8601. |
| 코드 식별 | `git_commit`, `git_dirty`, `provenance_complete` | 모든 실행 | 실행 시점의 전체 커밋 SHA와 작업 트리 변경 여부를 기록한다. 공식 평가는 clean tree만 허용한다. 탐색 실행에서 dirty이면 trace에 `provenance_complete=false`를 표시하고, diff 위치·SHA는 로컬 결과 manifest에만 보존한다. 코드와 로컬 경로는 Langfuse로 보내지 않는다. |
| 코퍼스 출처 | `corpus_id`, `corpus_manifest_sha256`, `chunker_version`, `provenance_hash_format` | RAG 검색이 있는 실행 | 접두 일부가 아닌 전체 SHA-256을 기록한다. 현재 Windows 체크아웃과 동결 산출물의 일관성을 위해 hash는 UTF-8/LF canonical bytes 기준으로 계산하고 `provenance_hash_format=sha256-utf8-lf-v1`을 기록한다. |
| 평가셋 출처 | `is_official_evaluation`, `eval_dataset_id`, `eval_dataset_version`, `eval_dataset_sha256`, `provenance_hash_format` | 평가 실행 | 공식 동결셋 평가에만 ID·버전·전체 SHA를 채운다. smoke에는 `false`와 null을 기록해 공식 평가로 오인하지 않게 한다. 해시는 코퍼스와 같은 canonical 형식을 사용한다. |
| 질문 연결 | `query_id` 또는 `case_id`, `final_action`, `steps`, `citation_refs` | 질문 단위 trace | 공식 평가에는 동결셋의 안정 ID를 사용한다. smoke에는 별도 case ID를 쓴다. `citation_refs`는 `{chunk_id, page}` 목록이며 인용 원문은 넣지 않는다. |
| 검색 span | `retriever_method`, `retrieval_model_id`, `retrieval_model_revision`, `embedding_model_id`, `embedding_model_revision`, `reranker_model_id`, `reranker_model_revision`, `index_id`, 선택적 `index_manifest_sha256`, `retrieval_config_id`, `retrieval_config_sha256`, `top_k`, `retrieved_refs` | 검색 실행 | 실제 사용한 구성만 기록한다. 예: BM25 `k1/b`, RRF `rrf_k`; 재현에 필요한 안전한 파라미터는 값으로 보존한다. `retrieved_refs`는 상위 결과의 `{chunk_id, rank, score, score_name}`만 기록한다. 점수 척도는 검색 방식과 함께 보존한다. 청크 본문·사용자별 필터 값은 기록하지 않는다. 사용하지 않은 검색기 필드는 생략한다. |
| 생성 span | `input` 실제 요청 messages와 안전한 호출 옵션, `output` 모델이 반환한 메시지·tool call, `provider`, `requested_model`, `returned_model`, `model_revision`, `temperature`, `max_tokens`, `prompt_name`, `prompt_version`, `prompt_template_sha256` | 실제 생성 시도마다, 재시도 포함 | 모델에 전달한 messages와 모델 반환 출력을 원문 그대로 저장한다. 사용자 질문·코드·보안 내용과 검색 문맥이 포함될 수 있다. 각 재시도는 해당 시도의 입력을 보존하고, 출력은 응답을 받은 경우에 기록한다. 애플리케이션 공급자 API 키·인증 헤더·예외 메시지·별도 hidden reasoning 필드는 기록하지 않는다. 사용자가 프롬프트 안에 직접 넣은 비밀값은 입력 원문 보존 결정에 따라 기록된다. 정적 prompt template hash도 버전 식별을 위해 기록할 수 있다. |
| 사용량·지연 | `input_tokens`, `output_tokens`, `total_tokens`, `cost_usd`, `usage_source`, `cost_source`, `finish_reason`, `usage_status` | 생성 실행 | 공급자 보고값만 기록하고 출처를 구분한다. 비용·사용량이 없으면 0이나 추정치 대신 null과 `usage_status=missing` 또는 `partial`을 남긴다. 지연은 Langfuse span/trace 관측 시간으로 확인하고 별도 `latency_ms`와 중복 합산하지 않는다. |
| 처리 상태·재시도 | `result_status`, `failure_stage`, `error_type`, `provider_http_status`, `retry_count`, `attempt_index` | 모든 실행 | `result_status`: `success`, `partial`, `error`, `skipped`. 각 실제 시도는 별도 자식 관측으로 남기고 마지막 결과와 구분한다. 예외 메시지·인증정보는 기록하지 않는다. |
| 평가 점수 | `score_name`, `score_value`, `score_unit`, `evaluator_version` | 채점 기준과 평가기가 사전 확정된 경우 | 확정된 평가기 결과만 Langfuse score로 연결한다. 모델 자기평가나 미정의 점수는 넣지 않는다. 정답 라벨은 생성 입력과 분리한다. |
| 대화 사용자 | `session_id`, `user_id` | 인증된 실제 워크플로에 한함 | `session_id`는 워크플로의 무작위 `execution_id`를 원문으로 기록하며 승인 재개에도 재사용한다. `user_id`는 해당 요청의 인증된 JWT `sub`를 원문으로 기록한다. 두 값은 Langfuse first-class trace attributes로 root와 child spans에 전파한다. 오프라인 평가에서는 실제 사용자가 없으므로 둘 다 생략한다. |
| 입력·출력 확인 | 모델 generation의 실제 `input`·`output`; `query_id`/`case_id` | 모든 생성 시도 | 원문은 generation observation에 저장한다. 검색 전용 observation과 HTTP observation에는 원문을 넣지 않는다. 애플리케이션 공급자 인증정보·예외 메시지·별도 hidden reasoning 필드는 제외한다. 프롬프트 원문에 사용자가 직접 포함한 민감값은 기록된다. 공식 평가 산출물은 기존대로 로컬에 보존하고 ID로 연결한다. |

실행 설정과 provenance는 metadata에, 실제 모델 messages와 반환 메시지는 generation observation의 `input`/`output`에 기록한다. 생성되지 않은 평가 라벨·`answer_value`·`evidence_quote`는 별도 평가 데이터로 기존대로 로컬에 둔다. 검색 전용 observation은 본문 대신 청크 참조와 점수만 기록한다. 원문 입력·출력에는 별도 콘텐츠 hash를 추가하지 않는다.

## 현재 구현 연결 상태 (2026-11-02 확인)

아래 상태는 필드 계약과 현재 기록 경로를 구분한다. `설계 확정`은 바로 운영 trace에 이미 수집된다는 뜻이 아니다.

| 항목 | 현재 근거 | 상태 |
|---|---|---|
| span 계층·모델 이름 | `backend/services/langfuse_service.py`의 `observe(name, kind, model)`과 부모 연결 | 공통 도우미가 지원 |
| observation 시작·종료·duration | `observe()`와 수동 start/end가 SDK observation을 열고 닫음 | 검색 trace duration 2.93s 확인; LLM generation·재시도·backoff duration은 코드 연결 상태이며 실제 trace는 미확인 |
| HTTP 상태·등록 route·결과 건수 | `Observation.metrics()` | 제한된 필드만 지원 |
| 입력/출력 토큰·비용 | `Observation.usage()` | 정수 토큰과 명시된 비용만 지원. `complete()`와 ChatModel callback의 generation observation에 공급자 보고값 연결 |
| 예외 상태 | 관측 종료 시 오류 수준과 예외 클래스 기록 | 예외 클래스만 지원. 메시지는 제외 |
| 실행 ID·단계·Git SHA/dirty | 서비스 및 평가기 질문별 root trace에 연결 | 서비스 검색 smoke 1건에서 확인; 평가기 root trace는 코드 연결 완료, 전체 실행은 미확인 |
| 코퍼스·평가셋 hash 연결 | 서비스와 평가기 trace에 전체 manifest/dataset hash 연결 | 서비스 trace의 전체 manifest hash 확인; dataset v1 canonical hash는 FROZEN 값과 일치; 평가기 전 문항 전송은 미확인 |
| 질문 ID·최종 행동·단계·인용 | 평가기 root에 `query_id` 연결; 생성/Agent 결과 필드는 미구현 | 평가기 query ID 연결은 코드 완료, 전체 실행은 미확인; 답변 필드는 후속 |
| 검색 후보 ID·순위·점수·설정 | 서비스 BM25와 평가기 BM25/dense/RRF span에 연결 | 서비스 BM25 1건의 ID·순위·점수·설정 확인; 평가기 검색 span은 코드 연결 완료, 전체 실행은 미확인 |
| 요청 모델·응답 모델·재시도 | `complete()`의 요청 시도별 generation과 ChatModel callback의 요청별 generation, 재시도 backoff span | 모델·시도 번호·재시도 수·상태·오류 클래스 기록 경로 연결; prompt version은 호출부 제공 전까지 없음; 실제 trace 미확인 |
| generation 실제 입력·출력 | `Observation.generation_io()`; `complete()` 요청 attempts; `LLMRunUsage.callback_handler()`의 ChatModel callback | 실제 요청 messages/options와 반환 메시지/tool calls를 연결; hidden reasoning·인증정보·예외 메시지는 제외; 코드 연결 완료, Langfuse 실 trace 미확인 |
| 검색 모델 revision | baseline은 KURE 모델 ID만 지정하고 revision pin은 없음 | 모델 revision을 재현할 수 없으며 코드 trace에서도 미기록 |
| 평가 점수·사용자/세션 연결 | `create_evaluation_score()`가 query trace ID로 numeric score를 등록; `trace_attributes()`가 인증된 원문 사용자 ID와 execution ID를 Langfuse trace attributes로 전파 | 코드·단위 시험과 synthetic `Q001` trace의 실제 score·사용자·세션 UI 확인 완료 ([검증 기록](../G6_LANGFUSE_SMOKE_20261109.md)); 전체 v2 점수 전송과 대시보드 캡처는 별도 실행 필요 |
| SDK 버전 호환 | 저장소 고정 5.0.4; 이번 smoke는 Langfuse 서버 4.72.0에서 수신 | 고정 버전 5.0.4의 score API 및 trace attribute를 실제 서버에서 확인 |

2026-10-30 실제 검색 smoke는 trace `acd3df161c6cc7c19071b6a3490d5b18`에서 확인했다. 해당 trace는 입력 원문 없이 검색 결과 ID·순위·점수와 BM25 설정을 표시했다. 앞서 별도 실행한 `proj3.smoke.generation.single_case` 한 건은 당시 실행 코드대로 질문·답변 원문이 이미 기록되어 있다. 과거 trace는 이번 정책 변경으로 소급 수정되지 않으며, 새 계약은 이후 생성 호출에 적용한다.

## 그래프 결과 observation 확장

### Why
그래프의 노드별 Duration은 이미 trace에 있지만, 각 노드가 어떤 제한된 상태로 끝났는지와 workflow 최종 결과를 확인하기 어렵다. 재시도·실패·승인 대기 경로를 결과와 연결해 볼 수 있어야 한다.

### Goal
- 실제 실행된 각 그래프 노드를 workflow root 아래 자식 observation으로 기록하고 Duration과 안전한 결과 요약을 제공한다.
- workflow root에 최종 상태, 고정된 failure code, 검색·재작성·검증·Deep Agent·G4 멀티 에이전트 시도 수와 상태, citation chunk ID를 기록한다.
- Out of Scope: 전체 graph state, 질문·코드·초안·답변·청크 본문을 이 확장의 요약 필드에 복제하는 것, 그래프 제어 흐름 변경.

### What
- 각 노드 호출·재실행은 `proj3.graph.{node}` observation으로 분리하며 상태·boolean 판단·재시도 횟수와 제한된 citation ID를 기록한다.
- workflow 반환 직후 root observation에 최종 상태와 실행 요약을 남긴다. 승인 interrupt는 `pending_approval`로 기록한다.
- Langfuse가 비활성화되거나 기록에 실패해도 기존 그래프 결과와 예외는 유지된다.

### How
- 공통 `Observation`에 graph-node와 workflow outcome 전용 기록 메서드를 추가한다. 고정 노드명·상태·실패 코드·비음수 횟수·opaque ID만 allowlist 검증한다.
- 입력·출력에는 구조화된 요약만 두고 임의의 상태 딕셔너리나 답변 본문을 직렬화하지 않는다.
- 관측 시작·종료 시각으로 Langfuse `Duration`을 제공하며 `duration_ms` metadata를 중복 기록하지 않는다.

### AC
- Given 그래프가 노드를 실행하거나 재실행함, When trace를 열람함, Then 호출별 child observation, Duration, 상태와 관련 재시도 수를 확인할 수 있다.
- Given workflow가 승인 대기·no result·승인·거부로 끝남, When root span을 열람함, Then 최종 상태·허용된 실패 코드·citation ID를 확인하고 전체 state와 원문 본문은 보이지 않는다.
- Given 그래프가 예외 또는 승인 interrupt로 끝남, When trace를 열람함, Then 예외 클래스만 기록되고 승인 interrupt는 error가 아닌 pending 상태로 표시된다.
- Given 계측이 꺼져 있거나 SDK 오류가 발생함, When 같은 그래프를 실행함, Then 업무 반환값·예외·제어 흐름은 동일하다.

## AC
- Given 키 없음/비활성/SDK 실패, When 요청·검색, Then 기존 응답·예외 유지.
- Given 실제 생성 요청에 질문·코드·보안 내용이 포함됨, When 각 provider 시도가 기록됨, Then 해당 generation `input`에서 전달 메시지를 확인할 수 있고 성공 응답의 `output`에서 반환 메시지를 확인할 수 있음.
- Given 재시도 가능한 오류 뒤 성공, When trace를 열람, Then 각 시도별 입력이 남고 실패 시도에는 출력이 없으며 성공 시도에는 모델 출력이 남음.
- Given 애플리케이션 공급자 API 키·HTTP 인증 헤더·예외 메시지·별도 hidden reasoning 필드, When trace가 전송됨, Then 해당 값은 기록되지 않음. 프롬프트에 포함된 사용자 제공 내용은 예외적으로 원문이 기록됨.
- Given 검색 전용 관측이나 HTTP body/query/header, When trace가 전송됨, Then 사용자 질문·문서·코드 원문은 해당 관측에 기록되지 않음.
- Given root 안 검색, When 실행, Then 같은 trace에 자식 관측 생성·root 종료 후 flush.
- Given 평가 query root와 검색 자식 span, When Langfuse trace를 열람, Then root와 각 검색 단계의 시작-종료 duration을 확인하고 별도 중복 `duration_ms` metadata를 만들지 않음.
- Given 잘못된 토큰·비용, When 기록, Then 거부. 실제 보고 값만 기록하고 비용을 추정하지 않음.
- Given 느린 전송, When flush 반복, Then 백그라운드 작업 수 1·대기 시간 제한.
- Given 동일 평가 질문, When 계측 전후 BM25, Then 청크·점수·순서 동일.
- Given official evaluation 한 문항, When root trace를 남김, Then 전체 코드 커밋·코퍼스 manifest hash·평가셋 hash·질문 ID·실행 설정으로 재현 대상을 특정.
- Given generation에서 usage가 없거나 부분 실패, When trace를 남김, Then 빠진 값을 0으로 바꾸지 않고 `usage_status`·`result_status`와 실패 단계가 보존.
- Given generation input/output 원문 기록 정책, When trace가 전송됨, Then 원문은 실제 generation observation에만 기록되고 애플리케이션 공급자 인증정보·HTTP 인증 헤더·예외 메시지·별도 hidden reasoning 필드는 포함되지 않음.
- Given 공식 평가가 dirty working tree에서 시작됨, When 사전 점검, Then 공식 실행을 거부.
- Given 재시도 중 한 번 이상의 실패 후 성공함, When trace를 읽음, Then 실패 시도와 최종 성공을 각각 구분할 수 있음.
- Given 재시도 가능한 오류가 발생함, When trace를 읽음, Then 전체 호출 span, 각 provider attempt generation, 재시도 backoff span의 `Duration`을 각각 확인하고 지연 metadata를 중복 합산하지 않음.
- Given Langfuse 계측 on/off, When 같은 입력을 실행, Then 계측이 검색 순위·모델 응답·업무 오류를 바꾸지 않으며 계측만을 위한 추가 모델 호출이 없음.

## Tool 실행 observation 확장

### Why
Deep Agent가 `read_candidate_chunk`를 호출하는지는 기존 trace에서 독립된 실행 구간으로 확인하기 어렵다. 호출별 지연, 선택된 후보와 실패 이유를 살펴볼 수 있어야 한다.

### Goal
- `read_candidate_chunk`의 각 실행을 graph node observation의 자식 span으로 기록하고 개별 Duration을 확인한다.
- 호출 순번, 안전한 chunk ID, 순위, 읽은 문자 수, 성공·실패 상태와 고정 오류 코드를 기록한다.
- Out of Scope: Tool 반환 본문·예외 메시지의 Tool span 복제, Tool 로직·예산·결과 변경.

### What
- Tool 함수를 실행할 때마다 `proj3.tool.read_candidate_chunk` observation을 생성하고 종료한다. 재호출은 별도 span으로 남긴다.
- 성공 결과에는 본문 대신 문자 수를 남기며, 오류에는 정해진 오류 코드만 기록한다.
- 계측 비활성화·SDK 오류는 Tool의 원래 반환값과 예외에 영향을 주지 않는다.

### How
- `Observation.tool_execution()`은 고정 Tool 이름·호출 순번·검증된 chunk ID/rank·문자 수·상태·allowlist 오류 코드만 metadata와 구조화 input/output으로 기록한다.
- Tool observation은 생성 시점의 graph node observation을 명시적 parent로 지정해 worker context가 달라도 같은 trace에 연결한다.
- Tool 입력 원문·청크 본문·예외 메시지는 Tool 요약 span에 기록하지 않는다. 실제 model request/response 본문은 generation observation 정책을 따른다.

### AC
- Given Deep Agent가 `read_candidate_chunk`를 호출함, When Langfuse trace를 열람함, Then 호출별 Tool child span과 Duration·호출 순번·chunk ID·rank·문자 수를 확인할 수 있다.
- Given Tool 실행이 성공함, When Tool span의 Input/Output을 열람함, Then 구조화 요약은 보이고 청크 본문은 Tool span에 포함되지 않는다.
- Given 후보 없음 또는 읽기 예산 초과, When Tool 실행이 실패함, Then 실패 span에 허용된 오류 코드만 기록되고 예외 메시지는 포함되지 않는다.
- Given Langfuse 비활성화 또는 SDK 오류, When Tool이 실행됨, Then 원래 Tool 반환값·예외·예산 동작이 동일하다.


## 내보낸 기록의 진단 가능성 보완 (2026-11-04)

### Why
117개 trace의 event 1,645개 중 generation 490개에 prompt 식별정보가 없고,
검증 노드 95개에 판정 이유가 없다. 상위 observation은 이 export에 포함되지 않았다.
### Goal
추가 모델 호출 없이 역할·프롬프트·출력 계약·판정 대상과 기록 제한을 구분한다.
Out of Scope: 검색·모델·판정 기준 변경, 원문 수집 활성화, 과거 trace 복구, 점수 생성.
### What
본문 기록이 꺼져도 호출 역할, 실제 토큰·비용, 입력 메시지 수·문자 수와 판정 대상을 확인한다.
### How
기존 callback과 graph 결과 관측을 확장한다. 부모의 허용된 provenance만 자식에게 전달한다.
prompt_name은 역할명이며 Langfuse 관리 프롬프트 버전으로 가장하지 않는다.
prompt_template_sha256와 response_schema_sha256는 실제 템플릿·출력 계약을 식별한다.
검증·근거 이유는 길이와 기록 상태만 기본 수집한다. 이유 원문은 기존 콘텐츠 동의가
켜진 경우에만 노드 output에 최대 1,200자 남기며 metadata에는 복제하지 않는다.
### AC
- Given 원문 기록 OFF, When 호출, Then 본문 없이 역할·크기·기록 제한 상태가 남는다.
- Given 실패 판정, When 결과 기록, Then 초안 ID·주장별 인용과 이유 기록 상태가 남는다.
- Given 상위 관측, When 자식 생성, Then 실행·질문·데이터셋 식별자가 보존된다.
- Given 계측 실패, When 업무 실행, Then 응답·판정·모델 호출 수는 달라지지 않는다.
