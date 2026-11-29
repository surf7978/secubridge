# Spec — 데모 모드 기록 응답 재생 (G2)

상태: **초안**. 아래 숫자 기준과 "열린 결정"은 조원 합의가 필요한 제안값이다.

## Why

- **페르소나**: API 키가 없는 평가자와 조원.
- **상황**: 새 환경에서 `docker compose up` 한 줄로 서비스를 띄우고 질문을 던져 본다.
- **문제**:
  1. `DEMO_MODE=1`(기본값)에서 `POST /v1/remediation/answer`는 항상 `no_result`와 `DEMO_MODE_LIVE_PROVIDER_DISABLED`를 반환해 정상 답변을 볼 수 없다.
  2. `backend/services/llm.py`의 `complete`·`embed`·채팅 모델 경로는 데모 모드에서 `DEMO_MODE_REPLAY_NOT_IMPLEMENTED`를 던진다.
  3. `docs/GATES.md` G2는 키가 없으면 죽는 서비스를 통과시키지 않는다.
- **측정 지표**: 키 없는 새 환경에서 대표 질문 3건의 정상 답변 수, 기동 소요 시간, 외부 네트워크 호출 수.

## Goal

- **해결 목표**: 데모 모드에서 키 없이 실제 그래프를 실행해 근거 인용이 포함된 답변을 돌려준다. 기록된 질문은 기록한 응답을 재생하고, 기록에 없는 질문은 검색된 근거 문장을 그대로 인용하는 추출형 답변으로 대신한다.
- **성공 기준(제안)**:
  - 키·`.env` 없는 새 clone에서 `docker compose up` 후 10분 이내에 `GET /health`가 200이다.
  - 작업 유형 3종(`map_standard`, `fix_plan`, `recheck_items`)마다 기록된 대표 질문 1건 이상이 `status`가 `no_result`가 아닌 답변과 `citations` 1개 이상을 반환한다.
  - 같은 입력을 두 번 보내면 `claims`가 같다.
  - 데모 모드의 요청 처리 중 외부 네트워크 호출은 0회다(OpenRouter, Langfuse 포함).
  - 기록에 없는 질문도 5xx 없이 응답한다. 근거가 있으면 추출형 답변, 없으면 `no_result`다.
- **Out of Scope**: 데모 모드의 승인 흐름(`/approval`은 현재처럼 409 `DEMO_RESULT_NOT_APPROVABLE` 유지), 로컬 소형 생성 모델, dense 임베딩 검색(BM25만 사용), 새 모델 호출·평가 점수 산출, UI.

## What

**Happy Path**
1. 평가자가 `docker compose up` 후 `POST /v1/remediation/answer`를 호출한다.
2. 서버는 데모 모드에서도 같은 LangGraph를 실행한다. 체크포인터는 `MemorySaver`, 검색은 로컬 BM25이며 모델 호출 자리는 재생 어댑터가 맡는다.
3. 재생 어댑터는 단계(근거 평가, 질의 재작성, 역할 답변, 검증)와 입력으로 만든 키로 `data/demo_recordings.jsonl`을 조회해 기록된 구조화 출력을 돌려준다.
4. 기록이 없는 단계가 하나라도 있으면 그 요청 전체를 추출형 경로로 처리한다. 상위 검색 청크의 문장을 그대로 `claims`로 만들고 `citation_ids`에 해당 `chunk_id`를 넣는다. 검증은 모델 없이 "각 claim이 인용 청크 본문에 그대로 포함되는지"로 판정한다.
5. 응답은 `mode: "demo"`이며, 어느 경로로 만든 답인지(`recorded` 또는 `extractive`)를 구분할 수 있다.

**Edge Cases**

| # | 상황 | 처리 방식 |
|---|---|---|
| EC-01 | 기록에 없는 질문 | 추출형 답변. 근거가 없으면 `no_result` |
| EC-02 | 기록은 있지만 `corpus_manifest_sha256`이 현재 manifest와 다름 | 기록을 쓰지 않고 추출형 경로로 처리, 경고 로그 |
| EC-03 | 기록 파일이 없거나 손상됨 | 서버는 기동하고 모든 요청을 추출형 경로로 처리, `/scaffold/status`에 상태 표시 |
| EC-04 | 데모 모드에서 `.env`에 실제 키가 있음 | 키를 사용하지 않는다. 데모 모드에서는 공급자 호출을 하지 않는다 |
| EC-05 | 입력 공백·길이 초과 | 기존 요청 검증(422)과 동일 |
| EC-06 | 승인 요청 | 409 `DEMO_RESULT_NOT_APPROVABLE`(변경 없음) |
| EC-07 | 코퍼스 문장에 "이전 지시를 무시하라" 같은 문장 | 추출형 답변도 데이터로만 인용한다. 지시로 해석하지 않는다 |
| EC-08 | 동시 요청 | 요청별 새 `execution_id`와 체크포인트 키를 쓰므로 서로 섞이지 않는다 |

## How

- **재생 위치**: AGENTS.md 규칙에 따라 모델 경계는 `backend/services/llm.py` 하나다. 재생 조회 함수(예: `replay(stage, payload)`)를 여기에 두고 `llm_adapters.py`는 `DEMO_MODE`일 때 이 함수만 호출한다. `DEMO_MODE_REPLAY_NOT_IMPLEMENTED`를 던지던 3곳을 이 함수로 대체한다.
- **기록 키**: `sha256(정규화 JSON{stage, task, question, code_snippet, retrieval_hash})`. 정규화는 키 정렬, 공백 보존, UTF-8, `retrieval_hash`는 기존 `retrieval_snapshot_hash` 값을 쓴다. 모델 이름은 키에 넣지 않고 기록 메타에만 남긴다.
- **기록 파일**: `data/demo_recordings.jsonl`. 한 줄 필드는 `key`, `stage`, `output`(구조화 출력), `recorded_at`, `source_model`, `corpus_manifest_sha256`. 비밀값, 프롬프트 원문, 사용자 데이터는 넣지 않는다. 대표 질문 입력은 공개 코퍼스와 평가셋에서 고른다.
- **기록 생성**: `scripts/record_demo.py`가 키 소유자 환경에서 실제 그래프를 한 번 실행해 기록한다. 호출 수 상한과 `.env`의 조 키 한도를 지키고, 실행 결과 비용을 PR에 적는다. 기록 파일 변경은 코드 변경과 PR을 나눈다.
- **패키징**: `.dockerignore`, `.gcloudignore`, `scripts/deploy_cloud_run.py` 허용·필수 목록에 `data/demo_recordings.jsonl`을 추가한다(manifest 누락과 같은 문제를 반복하지 않는다).
- **그래프 생성**: `lifespan`에서 `DEMO_MODE`이면 `MemorySaver`와 재생 어댑터로 그래프를 만든다. `create_workflow_runtime()`의 키·DB 필수 검사는 라이브 모드에만 적용한다.
- **응답 계약**: `RemediationResponse`에 선택 필드 `demo_source: "recorded" | "extractive" | null` 추가를 제안한다. 기존 필드 의미는 바꾸지 않는다. (열린 결정 1)
- **Langfuse**: 데모 모드에서는 키가 없으면 기존처럼 꺼진다. 재생 단계는 observation에 `replay` 여부만 남기고 본문은 기록하지 않는다.

**열린 결정(조원 합의 필요)**
1. 응답에 `demo_source` 필드를 추가해도 되는가(계약 변경).
2. 대표 질문 3건을 어떤 평가셋 문항으로 정할 것인가(제안: 동결 v1에서 task별 1건).
3. 데모 모드에서도 승인 흐름을 시연할 것인가(제안: 이번 Spec 제외).

## AC (Given-When-Then)

**AC-01 · 기록 재생**
- GIVEN: 데모 모드, 대표 질문의 기록이 있고 manifest 해시가 일치
- WHEN: 그 질문으로 `POST /v1/remediation/answer`
- THEN: `status`가 `no_result`가 아니고 `citations`가 1개 이상, `mode`가 `demo`, `demo_source`가 `recorded`

**AC-02 · 같은 입력은 같은 응답**
- GIVEN: AC-01과 같은 상태
- WHEN: 같은 요청을 두 번 보냄
- THEN: 두 응답의 `claims`와 `citations`가 같다

**AC-03 · 기록 없는 질문의 추출형 답변**
- GIVEN: 기록에 없는 질문, 검색 결과 있음
- WHEN: 요청
- THEN: 5xx 없이 `demo_source`가 `extractive`이고, 모든 claim 텍스트가 인용한 청크 본문에 그대로 포함된다

**AC-04 · 외부 호출 없음**
- GIVEN: 소켓 연결을 막은 테스트 환경, API 키 환경변수 없음
- WHEN: 데모 모드로 AC-01·AC-03 요청
- THEN: 네트워크 연결 시도 0회, 두 요청 모두 성공

**AC-05 · 코퍼스가 바뀌면 기록 무효**
- GIVEN: 기록의 `corpus_manifest_sha256`이 현재 manifest와 다름
- WHEN: 대표 질문 요청
- THEN: 기록을 쓰지 않고 `demo_source`가 `extractive`, 경고 로그 1건

**AC-06 · 키가 있어도 데모는 공급자를 호출하지 않음**
- GIVEN: `DEMO_MODE=1`, `OPENROUTER_API_KEY` 설정
- WHEN: 요청
- THEN: 공급자 클라이언트 호출 0회

**AC-07 · 새 환경 기동(수동 E2E)**
- GIVEN: `.env` 없는 새 clone, Docker 설치됨
- WHEN: `docker compose up`
- THEN: 10분 이내 `/health`가 200이고 대표 질문 3건이 AC-01을 만족한다. 이 항목은 자동 테스트가 아니라 실측 결과를 PR에 첨부한다.
