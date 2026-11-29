# Langfuse·CI·Postgres 통합 검증 보강

## Why

G6 관측 보고서에는 문항별 trace id가 있지만 Langfuse score가 직접 연결되지 않았다. 운영 trace에는 사용자·세션 식별자도 없다. CI는 전체 pytest만 실행하며 Postgres 승인 재개 통합 시험은 전용 DB가 없으면 건너뛴다. 이 상태에서는 평가 점수 회귀와 실제 프로세스 재시작 후 재개를 매 PR마다 확인할 수 없다.

## Goal

- 실제 워크플로 trace와 그 자식 span에 인증된 요청자의 원문 `user_id`와 해당 실행의 원문 무작위 `execution_id`를 `session_id`로 기록한다. 승인 재개 trace는 같은 `session_id`를 사용한다.
- 오프라인 평가에는 실제 사용자가 없으므로 `user_id`를 만들지 않는다. 평가 점수는 `trace_id`, `run_id`, `query_id`, dataset hash로 연결한다.
- 평가 결과의 관련 문항별 BM25·Dense·RRF `Recall@5`, `Recall@10`, `MRR`, `nDCG@10`을 Langfuse score로 연결한다. 비관련 문항에 근거가 없는 순위 점수를 정답 점수처럼 등록하지 않는다.
- CI의 고정 v2 표본은 `Q001`, `Q003`, `Q005`, `Q008`, `Q010`, `Q032`, `Q036`, `Q039`로 둔다. 서비스 기본 검색기 BM25의 기준 대비 `Recall@5` 또는 `MRR` 절대 하락이 `0.02` 이상이면 CI를 실패시킨다.
- GitHub Actions의 전용 Postgres job에서 `tests/test_postgres_approval_resume.py`가 건너뛰지 않고 통과한다.
- Out of Scope: 청크 크기 실험, 비관련 문항의 새 합성 점수, CI에서 외부 LLM·임베딩·Langfuse 서버 호출, 운영 DB 사용.

## What

- 사용자 요청 trace는 인증된 principal id와 workflow execution id를 Langfuse의 first-class trace attributes로 갖는다. workflow child spans는 두 값을 상속한다.
- 승인 대기 후 별도 프로세스에서 재개하면 새 trace가 생길 수 있지만 같은 execution id를 `session_id`로 사용해 Langfuse에서 실행 단위로 함께 찾을 수 있다. 현재 호출자의 `principal.user_id`를 해당 요청 trace의 `user_id`로 기록한다.
- 평가 runner는 기존 문항별 trace id를 이용해 평가 score를 직접 등록하고, 전송 완료 수를 로컬 실행 결과에 기록한다. Langfuse가 비활성화되거나 전송에 실패해도 평가 결과 생성은 성공한다.
- CI 점수 비교는 동결 v2 파일과 canonical corpus의 해시를 검사하고 위 8개 문항의 실제 기본 BM25 검색 결과를 계산한다. 고정 baseline 및 설정과 해시가 다르면 실패시킨다.
- Postgres job은 격리된 `g4_test_*` DB만 사용한다. 프로세스가 달라진 재개, 검색·작성·검증 중복 호출 방지, 동일 승인 멱등성, 반대 승인 409를 확인한다.

## How

- Langfuse SDK 5.0.4의 `propagate_attributes(user_id=..., session_id=...)`를 root observation 안에서 사용해 Langfuse 전용 first-class trace fields와 child propagation을 적용한다. raw values는 metadata-only fields에 복제하지 않는다.
- SDK `create_score(trace_id=..., data_type="NUMERIC")`를 사용하는 안전한 helper를 둔다. 값은 사전 정의한 metric names와 0–1 범위만 허용하고 metadata에는 비민감한 run/dataset/evaluator 식별자만 넣는다.
- CI baseline은 현재 main의 canonical v2 corpus와 평가셋으로 만든 별도 JSON artifact다. 측정 대상은 `backend.rag.retrieve.retrieve`이며 결과는 문항별 순위와 평균 점수를 모두 비교한다.
- 오프라인 평가 runner는 실행 전에 저장소 `.env`를 읽어 평가용 Langfuse 전송 설정을 적용한다. 외부 전송은 설정된 경우에만 실행되고, CI는 Langfuse 키를 요구하지 않는다.
- CI는 GitHub Actions service container `pgvector/pgvector:pg16`과 고유 `g4_test_ci` 데이터베이스를 시작하고 `G4_TEST_DATABASE_URL`을 설정해 Postgres 시험 파일을 실행한다.
- CI와 시험 fixture에는 합성 사용자·세션 ID만 쓴다. `.env`, Langfuse credentials 및 실제 사용자 값은 workflow output이나 결과 artifact에 넣지 않는다.

## AC

| Given | When | Then |
|---|---|---|
| 실제 워크플로 요청 | root trace와 child spans 생성 | 두 span 모두 원문 인증 `user_id` 및 원문 `execution_id` 기반 `session_id`를 갖는다 |
| 승인 재개 요청 | 같은 execution을 새 프로세스에서 재개 | 새 trace의 `session_id`가 시작 trace와 같고 `user_id`는 재개 요청의 인증 principal이다 |
| Langfuse disabled 또는 score endpoint 오류 | 평가 runner 실행 | 평가 JSON과 지표는 생성되고 업로드 실패가 평가를 중단하지 않는다 |
| official evaluation의 관련 문항 | 점수 계산 후 Langfuse 전송 | 해당 문항 trace에 세 검색기별 사전 정의 점수들이 직접 연결된다 |
| 동결 평가셋·코퍼스 해시가 baseline과 일치 | CI 평가 단계 실행 | 8개 문항 BM25 지표를 재현해 기준과 비교한다 |
| `Recall@5` 또는 `MRR` 하락이 `0.020` 이상 | CI 평가 단계 실행 | job 실패 및 회귀 문항별 차이 출력 |
| 하락이 `0.020` 미만 | CI 평가 단계 실행 | 점수 gate 통과 |
| PR workflow의 Postgres job | 재시작 재개 시험 실행 | 전용 DB에서 건너뛰지 않고 통과하며 승인·재개 계약을 확인한다 |
