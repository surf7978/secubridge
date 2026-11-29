# 팀 공통 Langfuse 실행

공통 모듈 PR과 후속 서비스 연결 PR까지 적용해야 아래 HTTP/검색 trace가 생성된다.
코드를 pull하고 `pip install -r backend/requirements-dev.txt`로 의존성을 설치한다.
각자 프로젝트 루트 `.env`에 같은 프로젝트의 새 키를 설정한다. `.env`·실제 키는 Git에 올리지 않는다.

```dotenv
LANGFUSE_BASE_URL=https://langfuse.34.158.201.185.sslip.io
LANGFUSE_PUBLIC_KEY=
LANGFUSE_SECRET_KEY=
LANGFUSE_ENVIRONMENT=local
LANGFUSE_ENABLED=1
```

`uvicorn backend.main:app --reload` 실행 후 `/`에 접속하면 `proj3.http`가 기록된다.
`backend.rag.retrieve.retrieve(...)`는 `proj3.rag.retrieve` span을 만들고, 결과 건수와 상위 10개 청크의 ID·순위·검색 점수를 기록한다. BM25 설정과 코퍼스 manifest hash도 기록한다.
질문·청크 본문·코드·정답 라벨은 기록하지 않는다. 평가셋의 `query_id`와 청크 ID로 결과를 연결한다.

`python evals/run_baseline.py dataset_v1.jsonl`은 질문마다 `proj3.eval.query` root trace를 만들고 BM25·KURE dense·RRF 검색을 각각 자식 span으로 남긴다. 각 span에는 상위 10개 ID·순위·점수와 검색 설정이 기록된다. 로컬 결과 JSON의 `run_id`와 문항별 `langfuse_trace_id`로 양쪽을 연결한다. Langfuse가 비활성화되거나 전송에 실패해도 검색 결과와 지표 계산은 계속된다.

평가 runner는 저장소 `.env`를 읽어 기록 설정을 적용한다. Langfuse score 연결 smoke는 [2026-11-09 검증 기록](./G6_LANGFUSE_SMOKE_20261109.md)을 참고한다. 이 기록은 synthetic ID를 쓴 단일 문항 확인이며 전체 평가 실행 결과가 아니다.

동결 v1/v2 평가에서 관련 문항의 BM25·Dense·RRF별 `Recall@5`, `Recall@10`, `MRR`, `nDCG@10`을 Langfuse numeric score로 해당 문항 trace에 직접 연결한다. score metadata에는 run ID, query ID, 평가셋 SHA-256, evaluator 버전, 검색기만 기록한다. 비관련 문항에는 검색 정답 점수를 등록하지 않는다. 실행 JSON의 `langfuse_score_count`는 큐에 넣은 score 수이며, `langfuse_flush_completed`는 span과 score 전송 flush 결과다. 전송 장애는 평가 결과를 중단하지 않는다.

실제 `/v1/remediation/answer` trace에는 인증 JWT의 `sub`를 원문 `user_id`로, 요청별 무작위 `execution_id`를 원문 `session_id`로 기록한다. 승인 재개는 같은 실행 ID를 세션 ID로 사용하며, 재개 요청 trace의 `user_id`는 그 요청을 인증한 사용자(검토자 포함)다. 사용자 ID와 세션 ID는 Langfuse first-class trace attributes로 root와 이후 생성된 child spans에 전파하고 metadata에 중복 복사하지 않는다. 현재 서비스는 대화 전체 ID 대신 한 워크플로 실행(승인 대기·재개 포함)을 session 단위로 본다. 오프라인 평가는 실제 사용자가 없으므로 둘을 만들지 않는다.

trace duration은 Langfuse SDK가 각 HTTP·그래프·검색 span의 시작과 종료로 계산한다. 평가 baseline의 `proj3.eval.query` 아래 BM25·Dense·RRF span과 운영 그래프 노드 span을 열어 단계별 시간을 확인한다. 같은 값의 `latency_ms` metadata를 추가하지 않는다.

각 observation의 `Duration`은 SDK가 시작부터 종료까지 자동 계산한다. trace 상세에서 `proj3.eval.query`는 질문별 전체 검색 구간을, BM25·Dense·RRF 자식 span은 각 단계의 구간을 보여준다. 검색 베이스라인 경로에는 generation 호출이 없으므로 생성 응답 시간은 포함되지 않는다. 동일 시간을 `duration_ms` metadata로 중복 기록하지 않는다.

평가셋 해시는 UTF-8 텍스트의 CRLF/CR을 LF로 정규화한 뒤 계산한다(`sha256-utf8-lf-v1`). 동결 여부와 코드 커밋·작업 트리·코퍼스 manifest hash가 모두 확인된 실행만 `is_official_evaluation=true`로 표시한다. 데이터셋이 동결되어 있어도 코드가 수정 중이면 `_provenance_incomplete.json` 결과를 만들고 기존 공식 baseline 결과를 덮지 않는다.
키 없음/`LANGFUSE_ENABLED=0`/서버 장애에도 기존 서비스 결과를 유지한다. 설정 변경 후 앱을 재시작한다.
HTTP request와 검색 span에는 질문·문서·코드·본문/쿼리/헤더·예외 메시지를 수집하지 않는다. 검색 span은 원문 대신 상태·설정·건수·청크 참조와 점수만 기록한다. 생성 모델 generation observation은 실제 호출 메시지와 반환 메시지를 원문으로 저장하며, 사용자 질문·코드·보안 내용·검색 문맥·답변이 포함될 수 있다.
health/docs 폴링은 기록하지 않는다. HTTP trace 시간은 응답 헤더 생성까지이며 streaming 전체 시간은 아니다.
각 로컬은 같은 프로젝트에 모이고 `LANGFUSE_ENVIRONMENT`로 구분할 수 있다(비밀값을 넣지 않는다).

`backend.services.llm.complete()`은 `proj3.llm.complete` 전체 span 아래에 OpenRouter 요청마다 `proj3.llm.complete.attempt` generation observation을 만든다. 각 시도의 `input`에는 OpenRouter에 전달한 실제 model/messages/옵션을 저장하고, 응답을 받으면 `output`에는 반환된 choice의 메시지와 tool call을 저장한다. 오류 재시도에도 시도별 입력이 남고, 오류 메시지는 저장하지 않는다. 일시 오류 뒤 대기하는 구간도 `proj3.llm.retry_backoff` span으로 분리한다. 각 observation에 `attempt_index`, `retry_count`, `result_status`, `failure_stage`와 공급자 보고 usage를 남긴다.

독립 trace는 기본 `generation_smoke` phase를 사용한다. 모델 선정 실행은 `complete(..., phase="model_selection")` 또는 `callback_handler(phase="model_selection")`처럼 phase를 지정한다. 이미 부모 observation 안에 있다면 부모의 실행 메타데이터를 유지한다.

LangChain ChatModel의 trace-enabled `LLMRunUsage.callback_handler()` 하나가 모델 요청마다 generation observation을 열고 `on_chat_model_start`의 실제 messages를 `input`으로, `on_llm_end`의 반환 메시지와 tool call을 `output`으로 저장한 뒤 닫는다. 동시 등록된 batch/arm 예산 callback은 사용량만 세고 중복 trace를 만들지 않는다. 활성 부모 observation이 있으면 같은 trace의 자식으로 연결한다. 각 Observation `Duration`은 Langfuse SDK가 계산하며 `latency_s`를 duration metadata로 중복 기록하지 않는다.

```python
from backend.services.langfuse_service import observe, flush_observations
with observe("proj3.generation.workflow", kind="span"):
    response = complete(messages, model=model)
    # complete()가 자식 attempt와 retry-backoff observations를 남긴다.
# 최상위 관측이 끝난 뒤 flush
flush_observations()
```

`complete()`를 독립 실행하면 내부에서 flush를 요청한다. 이미 상위 observation 안에서 실행하면 상위 작업 종료 시 flush한다. callback 방식에서도 상위 trace를 직접 열지 않았다면 최상위 작업 종료 시 flush한다. 전체 그래프 상태와 별도 Tool 실행 결과는 자동 수집하지 않는다. 모델이 반환한 tool call과 다음 모델 호출에 전달된 messages는 각 generation I/O에 포함된다.

실제 모델 입력에 비공개 코드나 보안 취약점 내용이 있으면 Langfuse에서도 해당 원문을 열람할 수 있다. 애플리케이션의 OpenRouter API 키·HTTP 인증 헤더·예외 메시지와 별도 hidden reasoning 필드는 generation payload에 포함하지 않는다. 사용자가 프롬프트 본문에 직접 넣은 secret은 원문 수집 결정상 저장된다. Langfuse 프로젝트 접근 권한과 보존 정책에 맞춰 trace를 취급한다.
pytest는 기본 외부 전송 비활성화. 합성 연결 검증과 실제 모델 품질/평가 점수 연결은 구분한다.
SDK 5.0.4는 서버 4.59.0 이상 필요. GCP 기존 Cloud Run은 이 PR로 자동 재배포하지 않는다.
