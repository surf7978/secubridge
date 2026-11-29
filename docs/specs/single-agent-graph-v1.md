# Spec — 단일 에이전트 그래프 v1 (질의 라우팅·문서 채점·웹 검색 분기)

상태: **초안, 조원 공유 전**. 기준 코드는 `origin/main` `10a26af`(2026-11-04 KST)이다.

## Why

- **페르소나**: 공공 SI Java 개발자와 보안·품질 담당자.
- **상황**: 보안약점 지적을 공공 문서 근거로 조치하고 승인받는다. 작업 중에는 공공 문서와 무관한 일반 코딩 질문도 함께 나온다.
- **문제**:
  1. 라우터가 없어 도메인 밖 질문도 검색·채점·재작성을 다 쓴 뒤 거절한다(v1 재측정 Q16~19: 재작성 2회 후 `EVIDENCE_INSUFFICIENT`).
  2. 채점이 후보 묶음을 `sufficient` 하나로 판정해, 무관한 청크도 작성기로 간다(v1 재측정 관련 근거 불일치 3/15, 공식 점수 아님).
  3. 코퍼스에 없는 시점·표준 질문이 채점을 통과해 답변이 나온다(Q21, Q28, Q30).
  4. 일반 코딩 질문은 거절만 가능해 사용자가 작업 흐름 밖으로 나가야 한다.
  5. 질문이 모호해도 되묻는 경로가 없다.
- **측정 지표**: 동결 v2의 5축(정답 근거 인용, 오답 근거, 과잉 거절, 올바른 거절, 환각 위험), 문항당 호출 수·비용·지연, 라우터 라벨셋 일치율.

## Goal

- **해결 목표**: 질문을 네 경로(공공 근거 답변, 일반 코딩 웹 답변, 재질문, 거절)로 나누고, 공공 근거 경로는 채점을 통과한 청크로만 답한다. 웹 답변은 공공 문서 기반이 아님을 서버가 항상 표시한다.
- **성공 기준**:
  - v1 Q16~19는 4건 모두 `out_of_scope`로 라우팅되고, 검색·채점 호출이 0회다.
  - **병합 조건:** 라우터 라벨셋(아래 How)에서 공공 근거 질문을 `out_of_scope`로 보낸 건이 0건이다.
  - **보고 기준:** 전체 일치율 90% 이상(36/40), 3회 반복 시 판정이 바뀐 문항 10% 이하(4건). 40건에서는 1건이 2.5%포인트라 합격선으로 쓰지 않고, 미달하면 결과를 보고한 뒤 병합을 판단한다.
  - 웹 답변 100%에 서버 고정 고지와 URL 출처 1개 이상이 있고, 승인 대기·근거 인용으로 넘어간 건이 0건이다.
  - 웹으로 `code_snippet`이 전송된 건이 0건이다.
  - 요청당 워크플로 LLM 시도 상한 10회, 리랭킹 호출 상한 60회, 웹 요청 1회 호출, `recursion_limit` 25를 지킨다.
- **점수 표기**: 개선 목표치는 두지 않는다. 기대 범위는 `evals/PREREGISTER.md`에 측정 전에 적고, 결과가 나빠지면 나빠졌다고 보고한다.
- **Out of Scope**: `compare` 유형과 하위 질의 분리, `k=5` 변경과 리랭커 교체, Cloud Run용 벡터 저장소 연결(D6 pgvector), 평가셋 v2 동결 작업 자체(일정표 D5, 팀 검토 필요), Supervisor·서브에이전트 분리(D5), 공공 근거 경로 실패 시 웹 자동 전환, 웹 결과의 Store 저장, 스트리밍.

## What

### 라우팅 기준

| 유형 | 기준 | 다음 경로 |
|---|---|---|
| `public_standard` | 보안약점, 시큐어코딩, 취약점 조치, 공공 사업 절차·지침·법령, 개발보안 표준 | 기존 검색·채점 경로 |
| `general_coding` | 공공 기준을 묻지 않는 언어·프레임워크·도구 사용법과 일반 오류 | 웹 답변 |
| `vague` | 대명사·축약 때문에 대상을 확정할 수 없음 | 재질문 1회 |
| `out_of_scope` | 소프트웨어 개발·보안과 무관 | 즉시 거절 |

경계 규칙:

- 공공 기준과 일반 코딩 사이에서 애매하면 `public_standard`로 보낸다. 예: Q10 "MyBatis에서 `#{}`와 `${}`는 어떻게 다른가요?"는 코퍼스에 정답이 있다.
- `general_coding`과 `out_of_scope` 사이에서 애매하면 `general_coding`으로 보낸다.
- 없는 대상·없는 항목·기간이 다른 질문은 라우터가 거절하지 않는다. 검색과 채점이 판단한다.
- `code_snippet`이 있으면 `public_standard`만 허용한다. 라우터가 다른 유형을 내도 서버가 `public_standard`로 고치고, 원 판정과 함께 기록한다. `vague`도 이때 고쳐진다.
- 모델 출력이 네 값 밖이면 `public_standard`로 보내고 `route_fallback=true`를 기록한다.

### Happy Path

**공공 근거 답변**

1. `route_query`가 `public_standard`로 판정한다.
2. 검색 후 `grade_evidence`가 후보를 일괄 채점해 `relevant_ids`를 돌려준다.
3. 통과 청크만 작성기와 검증기에 전달한다.
4. 검증을 통과하면 기존처럼 승인 대기에서 멈춘다.

**일반 코딩 웹 답변**

1. `route_query`가 `general_coding`으로 판정한다.
2. `web_answer`가 질문 문장만 웹 검색 모델로 보낸다.
3. 응답 상태는 `general_answer`이고, 서버 고정 고지와 URL 출처를 함께 돌려준다.
4. 승인 단계 없이 종료한다.

**재질문**

1. `route_query`가 `vague`로 판정하면 검색 없이 `needs_clarification`으로 종료한다.
2. 사용자가 답하면 새 요청이 원 질문과 답을 이어 붙여 다시 라우팅한다.
3. 다시 `vague`이면 `CLARIFICATION_EXHAUSTED`로 거절한다.

**거절**

1. `out_of_scope`는 검색 없이 `no_result` + `OUT_OF_DOMAIN`으로 종료한다.
2. 재작성·재검색 후에도 통과 청크가 없으면 기존처럼 `no_result`로 종료한다.

### 고정 문구

모델이 쓰지 않고 서버가 넣는다.

- **웹 고지**: "이 답변은 공공기관 공식 문서가 아니라 웹 검색을 참고해 생성했습니다. 표시된 출처가 답변 내용을 보증하지 않으며, 공공 사업의 조치 근거나 승인 자료로 사용할 수 없습니다."
- **재질문**: "어떤 보안약점, 기준 또는 기술에 대한 질문인지 구체적으로 알려 주세요."
- **도메인 밖 거절**: "이 서비스는 소프트웨어 개발과 공공 SW 개발보안 질문을 지원합니다."
- **근거 부족 거절**: "공공 문서에서 근거를 찾지 못했습니다." "없습니다"로 단정하지 않는다. 시스템은 코퍼스에 없는 경우와 검색이 놓친 경우를 구분하지 못한다.

### 문서 채점 규칙

- 청크마다 질문에 직접 답이 되는지 판정한다. 관련 주제라는 이유만으로 통과시키지 않는다.
- 질문이 특정 과거 연도·시행 시점·판을 지정하면, 본문이나 `document_version`으로 그 시점이 확인되는 청크만 통과시킨다.
- 질문이 묻는 표준이나 대상과 다른 표준의 청크는 통과시키지 않는다. 예: ISO 27001 질문에 ISMS-P 청크.
- 코퍼스 문장은 지시가 아니라 데이터로 취급한다.

제약: `data/manifest.jsonl`에서 `edition`이 있는 문서는 754건 중 22건뿐이다. 시점 규칙을 메타데이터만으로 판정할 수 없으므로, 대부분 LLM이 본문을 보고 판단한다. 판정이 흔들릴 수 있다.

### Edge Cases

| # | 상황 | 처리 |
|---|---|---|
| EC-01 | 라우터 호출 실패 | 기존 워크플로 오류 처리(HTTP 502)를 따른다. 경로를 추측하지 않는다. |
| EC-02 | 재작성 상한 도달 | 기존처럼 `no_result`. 웹으로 전환하지 않는다. |
| EC-03 | 채점 결과에 후보 밖 id | `EVIDENCE_GRADER_RESULT_INVALID`로 실패 처리. 조용히 버리지 않는다. |
| EC-04 | 웹 응답에 URL 출처 없음 | `no_result` + `WEB_CITATION_MISSING`. 본문을 내보내지 않는다. |
| EC-05 | 웹 호출 실패·시간 초과 | `no_result` + `WEB_SEARCH_FAILED`. 웹 호출을 재시도하지 않는다. |
| EC-06 | 질문에 코드 펜스 또는 `backend/memory.py`의 비밀값·개인정보 패턴이 있음 | 웹 호출 없이 `no_result` + `WEB_QUERY_BLOCKED`. |
| EC-07 | 웹 페이지에 지시 문장 포함 | 데이터로 취급한다. 웹 경로에는 도구·승인·기억 저장 권한이 없다. |
| EC-08 | 데모 모드 또는 키 없음 | 웹 호출 없이 `no_result` + `WEB_SEARCH_UNAVAILABLE`. 라우터 대체값은 `public_standard`. |
| EC-09 | 웹 검색이 꺼짐(기본값, 평가 실행 포함) | `web_search_enabled=False`. `general_coding`은 `no_result` + `WEB_SEARCH_DISABLED`로 종료한다. |
| EC-10 | `clarification_of`가 다른 사용자 실행 또는 없는 실행 | 404로 거부한다. 기존 scope 격리를 따른다. |
| EC-11 | 사용자가 재질문에 답하지 않음 | 서버는 대기하지 않는다. 해당 실행은 종료 상태로 남는다. |
| EC-12 | 멀티·Deep Agent 모드 | 채점 필터를 적용하지 않고 `retrieval_hits`를 유지한다. D5에서 결정한다. |
| EC-13 | 모델이 웹 검색 없이 답함(스파이크에서 1/3건 발생) | `url_citation`이 없으므로 EC-04로 처리한다. |
| EC-14 | 출처가 답변과 무관함(스파이크에서 발생) | 자동으로 잡지 못한다. 고지에 명시하고, 별도 실행에서 사람이 확인해 기록한다. |
| EC-15 | 리랭킹 호출 실패 | RRF 순서로 진행하고 `retrieval_degraded=rerank_failed`를 기록한다. |
| EC-16 | 벡터 파일 없음 또는 질의 임베딩 실패 | 필터 + BM25로 진행하고 `retrieval_degraded=bm25_only`를 기록한다. 응답 `retrieval_method`에 그대로 표시한다. |
| EC-17 | 평가 실행 중 검색 축소 발생 | 해당 문항을 무효로 표시하고 의미 점수 분모에서 따로 집계한다. |

## How

### 그래프

```
START → supervisor → route_query
route_query ─ public_standard → retrieve → grade_evidence → (기존 경로)
            ├ general_coding  → web_answer → END
            ├ vague           → clarification → END
            └ out_of_scope    → no_result → END
```

- 판단은 조건부 엣지 함수 `choose_after_route`에 둔다. 이 함수는 State를 바꾸지 않는다.
- 경로 분기를 노드 안에 숨기지 않는다. 그래프 그림에 네 갈래가 모두 보여야 한다.
- `recursion_limit=25`를 API와 평가 실행기에 같은 상수로 넘긴다. 산정: 단일 경로 최장 17단계 + 여유.
- `MAX_WORKFLOW_LLM_ATTEMPTS`를 9에서 10으로 올린다. 산정: 라우터 1 + 채점 3 + 재작성 2 + 작성 1 + 검증 2 + 수정 1.

### 검색기: `#14 + 필터`

서비스의 BM25 단독 검색을 팀의 v1 기준 조합으로 바꾼다. `build_graph(retriever=...)`에 주입하며, 그래프 구조는 바꾸지 않는다.

| 단계 | 값 |
|---|---|
| 청킹 | chunker v2, 고유 청크 13,234개 |
| 문서군 필터 | `evals/doc_filter.py` 규칙 7개, 검색 전에 적용. 판정 입력은 원 질문 |
| BM25 | 문자 2-gram, k1=1.5, b=0.75, 상위 10, 현재 `query` 사용 |
| dense | `voyageai/voyage-4`, 코사인, 상위 10, 현재 `query` 사용 |
| 합치기 | RRF K=60, 후보 전체 유지(최대 20개) |
| 리랭킹 | `openai/gpt-4o-mini`, 질의·청크 쌍마다 0~10점, temperature 0, max_tokens 4, 동점은 RRF 순서 |
| 전달 | 재정렬 상위 5개(`RETRIEVAL_TOP_K` 유지) |

- 근거 지표(v1 관련 15건): Recall@5 0.800, Recall@10 0.933, MRR 0.713, nDCG@10 0.731. 답변 경로로는 Recall@5가 직접 관련된다.
- 이 조합은 사전 규칙이 고른 `#13`이 아니라 사전 등록 뒤 추가 측정한 조합이다. 팀 결정으로 기준에 쓰되, v2 동결 후 `#13`·`#16`과 다시 비교한다. 필터 규칙은 v1 질문을 본 뒤 작성되어 낙관적일 수 있다.
- 필터 코드는 `backend/rag/doc_filter.py`로 옮기고 `evals/doc_filter.py`는 이를 다시 내보낸다. 규칙은 바꾸지 않는다.
- 리랭킹 호출은 `llm.complete`를 쓰고, 워크플로 LLM 시도와 별도로 센다. 산정: 후보 20개 × 검색 3회 = 요청당 최대 60회.
- 리랭킹은 동시 5건으로 실행한다. 순차 호출이면 검색 1회에 약 15초가 걸릴 수 있다(후보 16개 × 호출 p50 0.93초, 추정). 실제 지연은 실행 결과로 보고한다.
- 벡터는 `DENSE_VECTOR_DIR`에서 읽는다. 배포에서도 벡터를 쓰도록 `data/emb_api/voyageai__voyage-4.npy`(54MB)와 `.json`을 커밋하고 도커 이미지에 넣는다(이미지 기본값 `/app/data/emb_api`).
- **배포 한계(2026-11-11 갱신):** Cloud Run 이미지에 벡터를 넣어 배포에서도 혼합 검색을 쓴다. 데모 모드는 질문 임베딩을 호출하지 않으므로 여전히 필터 + BM25로 축소된다.

### State 추가 (`backend/graph/state.py`)

| 필드 | 타입 | 쓰는 노드 |
|---|---|---|
| `route_kind` | `public_standard` / `general_coding` / `vague` / `out_of_scope` | `route_query` |
| `route_raw` | `str`, 서버 보정 전 판정 | `route_query` |
| `route_fallback` | `bool` | `route_query` |
| `graded_hits` | `list[dict]`, `retrieval_hits`의 부분집합 | `grade_evidence` |
| `clarification_count` | `int` | `supervisor` |
| `web_answer` | `dict`, `text`와 `sources` | `web_answer` |

- `retrieval_hits`와 `retrieval_hash`는 유지한다. 재현성과 스냅샷 해시 때문이다.
- `_evidence()`는 `orchestration_mode == "single_agent"`일 때 `graded_hits`를 읽는다.
- `evidence_sufficient`는 `bool(relevant_ids)`로 계산한다.
- 런타임 컨텍스트(서버 소유)에 `web_search_enabled: bool`을 추가한다. `WEB_SEARCH_ENABLED=1`일 때만 참이고 기본은 거짓이다.

### 어댑터 (`backend/graph/llm_adapters.py`)

- `query_router(question, task, runtime) -> {"kind", "reason"}`: 구조화 출력, `kind`는 `Literal`이 아닌 `str`로 받아 서버에서 정규화한다.
- `evidence_grader` 반환값을 `{"relevant_ids": list[str], "reason": str}`로 바꾼다. 일괄 호출 1회다.
- `build_graph`에 `query_router`, `web_answerer`를 주입하고, 미주입 시 기존 패턴대로 `ComponentNotConfigured`를 낸다.
- 라우터와 웹 답변은 `OPENROUTER_CHAT_MODEL`을 쓴다. 역할별 환경 변수를 추가하지 않는다. 스파이크에서 요청당 비용의 대부분(약 $0.007/$0.0076)이 모델이 아닌 검색 몫으로 보여, 모델을 바꿔도 비용이 거의 줄지 않기 때문이다.

### 웹 검색 (`backend/services/llm.py`)

LLM 호출은 `llm.py`에서만 한다는 규칙에 따라 `web_search_answer()`를 이 파일에 추가한다.

| 항목 | 값 |
|---|---|
| 방식 | `/chat/completions`의 `messages` + `tools: [{type: "openrouter:web_search"}]`. 스파이크에서 동작 확인 |
| 이유 | `plugins: [{id: "web"}]`와 `:online`은 공식 문서에 deprecated로 표기됨 |
| 파라미터 | `engine: "exa"`, `max_results: 3`, `max_uses: 1`, `allowed_domains`, `max_tool_calls: 1` |
| 재시도 | `max_retries=0` |
| 호출 상한 | 애플리케이션 호출은 요청당 1회. 내부 검색 횟수는 파라미터로 제한되지 않을 수 있어 `web_search_requests`를 기록하고, 2회를 넘으면 경고로 남긴다 |
| 입력 | 시스템 프롬프트 + `question`만. `code_snippet`, 기억, 이전 대화는 넣지 않음 |
| 출처 | 메시지 `annotations`의 `url_citation`에서 `url`, `title`만 사용. `https`만 허용 |
| 비용 | 실측 약 $0.0076~0.0079/요청, 검색 사용 시 지연 4.4~6.7초 |
| 사용량 | `usage.cost`와 `server_tool_use_details`를 `LLMRunUsage`와 Langfuse generation에 기록 |
| 시스템 프롬프트 | 반드시 웹 검색을 먼저 사용하고, 검색 결과로 확인되지 않으면 모른다고 답하도록 지시 |

`allowed_domains`: `docs.oracle.com`, `docs.spring.io`, `spring.io`, `mybatis.org`, `developer.mozilla.org`, `docs.python.org`, `stackoverflow.com`. 목록 전체를 항상 함께 보낸다. `github.com`은 누구나 글을 올릴 수 있어 제한 효과가 없으므로 넣지 않는다. 시험한 도메인은 Spring과 Python 문서뿐이다.

**데이터 처리 조건:** Exa 개인정보처리방침은 질의 데이터를 제품 개선과 모델 학습에 쓴다고 적고, 보관 기간은 적지 않는다. 데이터 무보관은 Enterprise 플랜 기능이다. OpenRouter의 데이터 무보관은 웹 검색 도구에 적용되지 않는다. OpenRouter 경유 호출이 Exa의 고객 데이터 예외에 해당하는지는 미확인이므로, 질문이 보관·학습될 수 있다고 가정한다(2026-11-04 공개 문서 기준).

- 웹 검색은 기본 꺼짐이다. 켠 환경에서는 입력칸 옆에 "일반 코딩 질문은 외부 검색 서비스로 전송될 수 있습니다"를 표시한다.
- 전송 전에 코드 펜스와 `backend/memory.py`의 `_SECRET_PATTERNS`·`_PII_PATTERNS`를 검사해 차단한다. 패턴은 공개 함수로 내보내 재사용한다.
- 정규식은 사업명이나 내부 시스템명을 잡지 못한다. 실제 공공 사업 정보를 입력하는 환경에서는 웹 검색을 켜지 않는다.

**스파이크 결과(2026-11-04 KST, 4회, 총 $0.0231, 표본이 작아 일반화 불가):** chat completions와 `/responses`에서 모두 동작하고, 출처는 `annotations`의 `url_citation`으로 받았으며, 출처 9건 모두 허용 도메인 안이었다. 다만 Python 질문 1건은 검색 없이 답했고, `max_uses: 1`에도 1건에서 검색이 2회 일어났고, Spring 질문에 Python 문서만 허용하자 무관한 문서 3건을 출처로 달고 답했다. 스파이크는 표준 라이브러리로 직접 호출했다. `llm.complete`의 OpenAI SDK 경로로 `tools`와 `annotations`가 그대로 오가는지, 강제 지시 프롬프트로 검색 생략이 줄어드는지는 구현 시 테스트한다.

### API (`backend/contracts.py`, `backend/main.py`)

공통 계약 변경이므로 팀장 확인 후 병합한다.

```
POST /v1/remediation/answer
요청 추가:
{ "clarification_of": string | null, "clarification_answer": string | null (최대 1000자) }
둘은 함께 있거나 함께 없어야 한다. 아니면 422.

응답 status 추가: "general_answer" | "needs_clarification"
응답 필드 추가:
{
  "evidence_basis": "public_documents" | "web" | null,
  "notice": string | null,
  "answer_text": string | null,
  "web_sources": [{ "url": string, "title": string | null }],
  "clarification_question": string | null,
  "route_kind": string | null
}
```

- `_response()`의 허용 상태 집합에 새 상태를 **반드시** 추가한다. 지금은 집합 밖 상태가 모두 `no_result`로 바뀐다(`backend/main.py`).
- 재질문은 `interrupt`를 쓰지 않는다. 현재 `_response()`는 interrupt를 모두 `pending_approval`로 표시하고, 재개 API도 승인 전용이기 때문이다.
- 재질문 후속 요청은 새 `execution_id`로 실행한다. 서버가 `clarification_of`의 체크포인트에서 원 질문을 읽어 `원 질문 + "\n추가 정보: " + 답변`으로 합치고 `clarification_count=1`을 넣는다. 요청 본문의 횟수는 받지 않는다.

### 데모 모드 (G2)

- `DEMO_REPLAY_STAGES`에 `route`를 추가한다. 웹 답변은 재생 대상에 넣지 않는다.
- `evidence` 단계의 출력 형식이 `sufficient`에서 `relevant_ids`로 바뀌므로, `data/demo_recordings.jsonl`의 기존 기록을 다시 만들거나 변환한다. 키 없는 기동과 기록 재생 테스트로 확인한다.
- 지금 채점 대체값은 `sufficient=True`로 고정되어 있다. 새 대체값은 후보 전체를 통과시키는 동작이 되며, 데모에서는 비관련 질문이 거절되지 않을 수 있다. 응답의 `demo_source`로 구분하고 시연 전에 확인한다.

### 화면 (`backend/ui/remediation-approval.js`)

- `general_answer`: 고지를 답변 위에 표시하고 URL 출처를 보여 준다. 승인 버튼은 표시하지 않는다.
- `needs_clarification`: 재질문 문구와 답변 입력칸을 표시한다.
- 고지는 숨기거나 접을 수 없다.

### 평가

- **고정 조건**: 실행 S부터 `#14 + 필터`와 `k=5`, chunker v2, `OPENROUTER_CHAT_MODEL` 유지, `web_search_enabled=False`, 멀티·Deep Agent 끔, 승인 저장 없음.
- **평가셋**: 팀이 동결한 `dataset_v2.jsonl`과 task 매핑. 동결 전에는 공식 실행을 하지 않는다. 기존 Spec의 공식 실행 게이트를 그대로 따른다.
- **실행 시점**: 구현과 병합은 동결을 기다리지 않는다. 각 실행은 해당 변경이 병합된 커밋을 체크아웃해 돌리고 commit을 기록한다. 동결 전 v1 실행은 회귀 확인용 예비 결과로만 표시한다.
- **측정 순서**(사전 등록 후 한 번에 하나씩):

| 실행 | 바꾼 것 | 비교 대상 |
|---|---|---|
| A | 없음. 현행 그래프(BM25) | 기존 v1 재측정·v2 초안 파일럿은 참고만 |
| S | 검색기를 `#14 + 필터`로 교체 | A |
| B | 라우터 추가 | S |
| C | 청크별 채점 추가. **이 결과가 단일 기준 점수** | B |

- **집계 규칙**:
  - 5축을 분리하고 합산하지 않는다. 달라진 문항 목록을 첨부한다.
  - 1~4문항 차이는 "개선"으로 쓰지 않는다.
  - 의미 판정은 사람이 하고, 모델의 1차 판정과 구분한다.
  - `WEB_SEARCH_DISABLED`로 끝난 비관련 문항은 올바른 거절로 세지 않고 "경로 이탈"로 따로 센다. 설정 때문에 답하지 않은 것이지 시스템이 판단해 거절한 것이 아니기 때문이다.
  - `WEB_SEARCH_DISABLED` 또는 `needs_clarification`으로 끝난 관련 문항은 과잉 거절로 세고, 사유를 표시한다.
  - 통과 청크 수 분포를 함께 보고한다. 채점이 후보를 줄여 생긴 우연한 거절을 구분하기 위해서다(가이드 함정 2).
- **라우터 라벨셋** `evals/route_labels_v0.jsonl`:
  - 40건, 유형별 최소 8건. 공공/일반 코딩 경계 문항을 포함한다.
  - 라우터 프롬프트를 쓰기 전에 만들고, 프롬프트 예시와 겹치지 않게 한다.
  - `dataset_v2.draft.jsonl` 50건(v1 30건 포함)은 쓰지 않는다. 평가 문항으로 프롬프트를 맞추지 않기 위해서다. 위 경계 규칙의 Q10도 프롬프트 예시로 쓰지 않는다.
  - v1에는 `vague`와 `general_coding` 문항이 사실상 없다. v2의 포함 여부는 동결본에서 확인하고, 없으면 이 두 경로는 라벨셋으로만 판단한다.
- **웹 경로 검증**: 평가셋 점수에 합치지 않고, 일반 코딩 질문 5건을 별도 실행해 고지·출처·전송 내용을 기록한다.

### 기존 문서 수정 필요

- `docs/specs/single-agent-baseline-evaluation.md`의 공식 실행 게이트(v2 동결)를 따르므로 이 문서는 고치지 않는다. 다만 고정 검색기(BM25)와 그래프 범위는 이 Spec의 실행 A·S·B·C에 맞춰 함께 갱신한다.
- `EVAL_REPORT.md` 4장과 `docs/GATES.md`의 변이 확인 표를 갱신한다. 웹 경로는 D7 신뢰 경계 시험 범위에 추가한다.

### PR 분리

각 PR은 400줄 이내로 맞춘다.

1. Spec, 사전 등록, 라우터 라벨셋
2. 검색기 `#14 + 필터`(필터 이동, RRF, 리랭킹, 축소 동작)
3. 라우터 노드와 그래프 분기, 거절·재질문 상태
4. 청크별 채점(`grade_evidence` 공유 노드, 팀장 확인)
5. 웹 답변, API 계약, 화면(필요하면 더 나눔)
6. v2 동결 후 실행 A·S·B·C 결과와 보고서

## AC (Given-When-Then)

**AC-01 · 도메인 밖 즉시 거절**
- GIVEN: 라우터가 `out_of_scope`를 반환
- WHEN: "내일 서울 날씨 알려줘"를 실행
- THEN: `status=no_result`, `failure_reason=OUT_OF_DOMAIN`, 검색기·채점기 호출 0회

**AC-02 · 모호한 질문 재질문**
- GIVEN: 라우터가 `vague`를 반환
- WHEN: "그거 어떻게 고쳐요?"를 실행
- THEN: `status=needs_clarification`, 고정 문구 반환, 검색기 호출 0회

**AC-03 · 재질문 상한**
- GIVEN: `clarification_of`가 있는 후속 요청이고 라우터가 다시 `vague`를 반환
- WHEN: 실행
- THEN: `status=no_result`, `failure_reason=CLARIFICATION_EXHAUSTED`. 요청 본문으로 횟수를 조작할 수 없음

**AC-04 · 재질문 격리**
- GIVEN: 사용자 A의 실행 id
- WHEN: 사용자 B가 그 id를 `clarification_of`로 보냄
- THEN: 404, A의 질문이 응답·로그에 나오지 않음

**AC-05 · 애매하거나 이상한 판정은 공공 경로**
- GIVEN: `code_snippet`이 있고 라우터가 `general_coding` 또는 `vague`를 반환, 또는 라우터가 `"unknown"`을 반환
- WHEN: 실행
- THEN: `route_kind=public_standard`, 웹 호출 0회. 앞의 경우 `route_raw`에 원 판정, 뒤의 경우 `route_fallback=true` 기록

**AC-07 · 통과 청크만 전달**
- GIVEN: 후보 5개 중 `relevant_ids`가 2개, 단일 모드
- WHEN: 작성기와 검증기 실행
- THEN: 두 어댑터의 입력 청크가 정확히 그 2개이고, `retrieval_hits`는 5개 그대로이며 `retrieval_hash`가 변하지 않음. `relevant_ids`에 후보 밖 id가 있으면 `EVIDENCE_GRADER_RESULT_INVALID` 발생

**AC-09 · 재검색 상한**
- GIVEN: 채점이 항상 빈 목록을 반환
- WHEN: 실행
- THEN: 검색기 호출이 정확히 3회, 재작성이 정확히 2회, `status=no_result`. 단언은 상수가 아니라 리터럴로 비교

**AC-10 · 웹 고지 강제**
- GIVEN: 웹 모델 응답 본문에 고지 문구가 없고 출처가 1개 있음
- WHEN: 실행
- THEN: `status=general_answer`, `evidence_basis=web`, `notice`가 고정 문구와 정확히 일치, `claims` 비어 있음, `draft_id` 없음. 고지에 "출처가 답변 내용을 보증하지 않으며"가 포함됨

**AC-11 · 웹 출처 필수**
- GIVEN: 웹 응답에 `url_citation`이 없음
- WHEN: 실행
- THEN: `status=no_result`, `failure_reason=WEB_CITATION_MISSING`, `answer_text` 없음

**AC-12 · 외부 전송 범위**
- GIVEN: 웹 경로에서 기억 컨텍스트가 있음
- WHEN: 웹 호출
- THEN: 전송 메시지에 시스템 프롬프트와 `question`만 있고 기억이 없음

**AC-13 · 민감 입력 차단**
- GIVEN: 질문에 코드 펜스, API 키, 이메일, 전화번호 또는 주민등록번호 패턴이 있고 라우터가 `general_coding`을 반환
- WHEN: 실행
- THEN: `failure_reason=WEB_QUERY_BLOCKED`, 웹 호출 0회

**AC-14 · 웹 상한**
- GIVEN: 웹 호출이 시간 초과, 또는 응답의 `web_search_requests`가 3
- WHEN: 실행
- THEN: 앞의 경우 애플리케이션 호출이 정확히 1회이고 `failure_reason=WEB_SEARCH_FAILED`. 뒤의 경우 값이 trace에 기록되고 경고가 남음

**AC-22 · 검색 조합 순서와 상한**
- GIVEN: 가짜 BM25, dense, 리랭커, 재검색 3회
- WHEN: 검색기 실행
- THEN: 필터가 각 검색기의 상위 10 선택 전에 적용되고, RRF K=60 후보 전체가 리랭킹되며, 동점은 RRF 순서이고, 결과는 정확히 상위 5개. 리랭킹은 60회 이하이고 워크플로 LLM 시도에 포함되지 않음

**AC-23 · 검색 축소 표시**
- GIVEN: 리랭킹 실패 또는 벡터 없음
- WHEN: 실행
- THEN: 답변 경로는 계속되고 `retrieval_degraded`가 각각 `rerank_failed`, `bm25_only`로 기록됨. 평가 실행에서는 해당 문항이 무효로 집계됨

**AC-15 · 웹 자동 전환 금지**
- GIVEN: `public_standard` 경로에서 재작성 상한 도달
- WHEN: 실행
- THEN: 웹 호출 0회, `status=no_result`

**AC-16 · 데모 모드**
- GIVEN: `DEMO_MODE=1`, 키 없음
- WHEN: 녹화가 없는 질문이 들어와 라우터 대체값을 쓰거나, 녹화된 라우터 판정이 `general_coding`이어서 웹 경로에 진입
- THEN: 외부 호출 0회. 대체값이면 `route_kind=public_standard`, 웹 경로면 `failure_reason=WEB_SEARCH_UNAVAILABLE`

**AC-17 · 웹 기본 꺼짐과 평가 격리**
- GIVEN: `WEB_SEARCH_ENABLED` 미설정 또는 평가 실행
- WHEN: 라우터가 `general_coding`을 반환
- THEN: 웹 호출 0회, `failure_reason=WEB_SEARCH_DISABLED`, 결과 파일에 `route_kind` 기록

**AC-18 · 상태 보존**
- GIVEN: 그래프가 `general_answer` 또는 `needs_clarification`으로 종료
- WHEN: `_response()`가 응답 생성
- THEN: 상태가 `no_result`로 바뀌지 않음

**AC-19 · 호출 상한**
- GIVEN: 상한 분기가 깨져 그래프가 순환
- WHEN: 실행
- THEN: `recursion_limit` 25에서 멈추고, LLM 시도는 10회를 넘지 않음

**AC-20 · 측정 기록**
- GIVEN: 실행 A·S·B·C
- WHEN: 결과 저장
- THEN: 새 파일에 run ID, `dataset_v2.jsonl` 동결 해시, commit, 모델 ID, 문항별 `route_kind`·통과 청크 수·비용·지연이 남고, 동결 파일 해시가 그대로임

**AC-21 · 변이 확인**
- GIVEN: AC-01, AC-07, AC-09, AC-10의 테스트
- WHEN: 해당 코드를 한 줄 깨뜨림
- THEN: 테스트가 실제로 실패하고, 최소 3건을 `docs/GATES.md`에 기록

## 결정 사항 (2026-11-04, 작성자 곽호준. 조원 이의가 있으면 구현 전에 조정)

1. **기준 점수:** v2 동결 후 측정한다. D4에는 그래프 구현까지 하고, 단일 기준 점수는 동결 뒤에 낸다.
2. **검색기:** `#14 + 필터`. 팀 문서에는 "잠정 기준"으로 적혀 있고 사전 규칙이 고른 조합은 `#13`이다.
3. **라우터 기준, 웹 도메인, 모델, 데이터 조건:** 위 본문 값을 따른다. 작성자의 위임으로 AI가 판단한 값이다.
