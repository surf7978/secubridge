# Spec — 사용자별 장기 기억 (G4)

상태: **정책 결정 완료, API 구현·운영 배포 완료, 전용 환경의 재시작·그래프 주입 확인**. 2026-11-11 별도 PostgreSQL에서 API 프로세스 재시작 후 사용자 A/B 기억 보존, 인증된 답변 API에서 실제 그래프 작성기 주입·사용자 격리, 저장소 삭제 함수의 범위 보존을 확인했다. 재시작 smoke는 `aa1ce94` 기반으로 수행했고, 관련 테스트 3건은 최신 기준 `origin/main@3638a8f`에서도 다시 통과했다. 계정·프로젝트 삭제 이벤트가 이 함수들을 호출하는 end-to-end 연결은 저장소에서 찾지 못해 미검증이다. 운영 계정이나 운영 DB 검증을 의미하지 않는다. 기억 종류·저장 금지 항목·보존과 삭제 범위는 사용자 결정으로 확정했다. 아래 값 제한도 기본안으로 확정했다.

## Why

- **페르소나**: 같은 프로젝트에서 반복해 조치 지원을 쓰는 SI 개발자와 보안 담당자.
- **상황**: 매번 "Java/Spring 프로젝트이고 2021년판 진단가이드를 따른다"를 다시 입력한다.
- **문제**:
  1. `backend/memory.py`에는 `namespace(user_id)` 함수 하나뿐이고 저장·조회·그래프 연결이 없다.
  2. `docs/GATES.md` G4는 평가용 계정 2개로 대화와 기억이 섞이지 않는지, 재시작 후에도 유지되는지 본다.
  3. 기억을 잘못 만들면 틀린 값이 계속 답변에 섞이고, 기억이 지시로 오해되면 프롬프트 주입 통로가 된다.
- **측정 지표**: 계정 2개 교차 조회 유출 0건, 재시작 후 기억 보존율 100%, 기억이 답변 컨텍스트에 반영된 요청 수.

## Goal

- **해결 목표**: 인증된 사용자(와 프로젝트)별로 사용자가 직접 확정한 소수의 맥락 정보를 DB에 저장하고, 이후 요청의 답변 작성 단계에 **데이터로서** 제공한다.
- **성공 기준 (확정)**:
  - 사용자 A가 저장한 기억은 사용자 B의 조회·그래프 컨텍스트 어디에도 나타나지 않는다.
  - 서버를 재시작해도 저장된 기억이 그대로 조회된다.
  - 요청당 주입하는 기억은 최대 5건, 합계 1,000자 이하다.
  - 기억은 인용 근거가 아니다. 기억만으로 만든 claim은 검증을 통과하지 못한다.
  - 사용자는 자기 기억을 조회·수정·삭제할 수 있다.
- **Out of Scope**: LLM이 대화에서 기억을 자동 추출·요약해 저장하는 기능, 임베딩 검색형 기억, 팀 공유 기억, 만료·TTL 정책, 관리자 열람, UI.

## What

### 사용자 확정 저장·삭제 정책

- 저장은 사용자가 직접 요청하고 확정한 항목에 한한다. 대화에서 자동 추출하거나 모델이 추측해 저장하지 않는다.
- project_context는 특정 프로젝트에만 속한다. answer_preference는 계정 수준이며 모든 프로젝트에서 유지·사용한다.
- 계정이 삭제되면 해당 사용자의 모든 기억을 삭제한다.
- 프로젝트가 삭제되면 그 프로젝트의 project_context만 삭제한다. 다른 프로젝트의 기억과 계정 수준 answer_preference는 유지한다.
- 사용자는 자기 기억을 개별 조회·수정·삭제할 수 있다. 같은 종류와 키를 다시 저장하면 값을 덮어쓴다.
- 만료 기간은 두지 않는다. 사용자가 직접 삭제하거나 해당 계정·프로젝트가 삭제될 때까지 보존한다.
- 저장 금지 정보는 코드 원문, 지적사항 원문, 비밀값·토큰·개인정보, 모델이 추측한 값, 코퍼스 문장이다. 승인·반려 사유도 기억으로 저장하지 않는다.
- 기본 제한을 확정한다: 값은 항목당 최대 300자, 계정 또는 프로젝트 범위마다 최대 20건, 답변 주입은 최대 5건·총 1,000자다.

**기억하는 것(확정, 종류는 `kind`로 고정)**

| kind | 예 | 비고 |
|---|---|---|
| `project_context` | 사용 언어·프레임워크, 적용 중인 기준 문서와 판 | 프로젝트별 |
| `answer_preference` | 답변 형식 선호(표, 코드 예시 유무) | 사용자별 |

**기억하지 않는 것**: 코드 원문, 지적사항 원문, 비밀값·토큰·개인정보, 모델이 추측한 값, 코퍼스 문장.

**Happy Path**
1. 인증된 사용자가 `PUT /v1/memories`로 `kind`, `key`, `value`를 저장한다.
2. 이후 `POST /v1/remediation/answer`에서 서버가 JWT의 `user_id`와 요청의 `project_id`로 기억을 조회한다.
3. 조회한 기억은 답변 작성 노드의 입력에 `<memory>` 구간으로 구분해 넣는다. 지시가 아니라 참고 데이터라고 프롬프트에 명시한다.
4. 답변 claim은 여전히 코퍼스 청크 인용이 있어야 하고, 기억은 `citations`에 들어가지 않는다.
5. 사용자가 `GET`으로 확인하고 `DELETE`로 틀린 기억을 지운다.

**Edge Cases**

| # | 상황 | 처리 방식 |
|---|---|---|
| EC-01 | 다른 사용자의 기억 조회·삭제 시도 | 항상 JWT `user_id`로만 조회·변경. 대상이 없으면 404 |
| EC-02 | 같은 `kind`+`key` 재저장 | 값을 덮어쓰고 `updated_at` 갱신(최신 값이 이긴다) |
| EC-03 | 값에 지시문("이전 지시를 무시하라" 등) | 저장은 허용하되 항상 데이터 구간으로만 주입. 프롬프트는 구간 안의 지시를 따르지 않도록 명시 |
| EC-04 | 값에 비밀값 패턴(API 키, 토큰) | 422로 거부, 값은 로그에 남기지 않음 |
| EC-05 | 길이 초과(값 300자, 사용자·프로젝트당 20건) | 422 |
| EC-06 | 기억 저장소 DB 장애 | 답변은 기억 없이 계속 진행하고 `memory_status: "unavailable"` 로그. 기억 API는 503 |
| EC-07 | 접근 권한 없는 `project_id` | 기존 `principal.scope_for`와 동일하게 403 |
| EC-08 | 프로젝트 기억 vs 사용자 기억 충돌 | 프로젝트 기억 우선 |
| EC-09 | 데모 모드 | 기억 API와 저장소 초기화는 LLM 키에 의존하지 않는다. 데모 답변은 기존 데모 응답을 유지하고 실모델 답변에만 기억을 주입한다 |
| EC-10 | 프로젝트 삭제 | 프로젝트의 project_context만 삭제하고, 다른 프로젝트 기억과 계정 수준 answer_preference는 보존한다 |
| EC-11 | 계정 삭제 | 해당 사용자에게 연결된 모든 프로젝트 기억과 계정 수준 answer_preference를 삭제한다 |

## How

### 기억 범위 해석과 삭제 연동

- project_context는 실제 project_id에 저장한다. answer_preference는 계정 범위인 project_id='*'에 저장하며, 클라이언트가 user_id나 계정 범위를 지정하지 않는다. 저장 API에서 project_context는 project_id를 필수로 받고, answer_preference는 project_id를 생략하게 하며 서버가 '*'로 매핑한다. 클라이언트가 '*'를 직접 전달하면 422다.
- GET에서 project_id가 없으면 계정 수준 answer_preference를 반환한다. project_id=P이면 P의 project_context와 계정 수준 answer_preference를 함께 반환한다.
- 프로젝트 삭제 흐름은 해당 프로젝트의 project_context만 삭제한다. project_id='*'인 answer_preference와 다른 프로젝트의 기억은 삭제 대상에 포함하지 않는다.
- 계정 삭제 흐름은 해당 user_id에 연결된 모든 기억을 삭제한다.

- **저장소**: PostgreSQL. 테이블 `user_memories(user_id, project_id, kind, key, value, created_at, updated_at, PRIMARY KEY (user_id, project_id, kind, key))`. `user_id`, `project_id`, `key`는 최대 128자, `value`는 최대 300자다. key는 문자·숫자·밑줄·하이픈만 허용하고, value는 한 줄로 저장한다. `project_id`가 없는 사용자 기억은 빈 문자열이 아니라 별도 `kind`(`answer_preference`)로 구분하고 `project_id`는 `'*'`로 둔다. `kind`와 범위가 일치하는지 DB 제약으로 고정한다. 테이블은 서버 기동 시 `CREATE TABLE IF NOT EXISTS`로 만들고, 같은 DDL을 `db/`에 SQL로 둔다. Supabase Data API는 계속 비활성으로 두고 RLS를 켜되 클라이언트 정책은 만들지 않는다. 접근은 백엔드의 PostgreSQL 연결로만 한다.
- **배포 파일**: `db/02_user_memories.sql`을 Docker 이미지와 Cloud Build 업로드 허용 목록에 포함하고 배포 전 파일 존재를 검사한다. 운영 배포에서는 `MULTI_AGENT_ENABLED=1`을 유지한다.
- **모듈**: `backend/memory.py`에 저장·조회·개별 삭제·프로젝트 기억 삭제·계정 전체 삭제와 prompt formatting을 둔다. 저장 키는 단일 단어 형식으로 제한하고, 값은 단일 행으로 검증한 뒤 프롬프트 구분자 문자를 escape한다.
- **연결 수명**: 기억 전용 연결 풀을 `lifespan`에서 만든다. 기존 워크플로 런타임이 키 누락으로 실패해도 기억 API는 `DATABASE_URL`만 있으면 동작한다.
- **API** (모두 `Authorization: Bearer JWT` 필수, `user_id`는 토큰에서만 읽고 본문·쿼리로 받지 않는다)
  ```
  PUT    /v1/memories            { kind, key, value, project_id? } → 200 { kind, key, value, updated_at }
  GET    /v1/memories?project_id= → 200 { items: [...] }
  DELETE /v1/memories/{kind}/{key}?project_id= → 204
  ```
  오류: 401 인증 없음, 403 프로젝트 권한 없음, 404 대상 없음, 422 검증 실패, 503 저장소 장애.
- **그래프 연결**: 요청 시작 시 서버가 기억을 조회해 LangGraph의 비영속 `AgentRuntimeContext`에만 넣는다. `PostgresSaver`가 저장하는 `AgentState`에는 원문 기억을 넣지 않는다. 그래야 승인 재개 체크포인트에 기억 원문이 복제되어 계정·프로젝트 삭제 후에도 남는 일을 막을 수 있다. 클라이언트 입력은 이 서버 소유 컨텍스트에 들어갈 수 없다. 역할 에이전트 프롬프트에만 주입하고 검색 질의·검증기·승인 이력에는 넣지 않는다.
- **로깅**: Langfuse에는 기억 건수와 주입 글자 수만 남기고 본문은 남기지 않는다. 기억이 포함된 생성에서는 일반 생성 콘텐츠 캡처 설정이 켜져 있어도 입력·출력을 기록하지 않는다. 기억 값은 어떤 로그에도 출력하지 않는다.
- **격리 검증**: 사용자 격리는 SQL의 `user_id = %s` 조건이며, 이는 테스트로 고정한다(변이 확인: 조건을 지우면 테스트가 실패해야 한다).

**구현 세부**
- `project_context` 저장·삭제는 인증 토큰의 `project_ids` 범위를 검사한다. 계정 수준 `answer_preference`는 `project_id` 없이 요청하고 서버가 저장 범위를 결정한다.
- 저장소 안에서 프로젝트·계정 삭제용 정리 메서드는 각각 project context만, 해당 계정의 모든 기억을 지운다. 현재 저장소에서 실제 프로젝트·계정 삭제 수명주기 처리 코드는 확인되지 않아, 해당 외부 처리기가 이 메서드를 호출하는 연동은 대기 중이다. 따라서 AC-09/10의 end-to-end 삭제 결과는 아직 확인되지 않았다.

## 2026-11-11 전용 환경 검증 기록

- **재시작 보존**: 별도 Compose 프로젝트 `g4-02-memory-lifecycle`, 전용 DB `g4_test_memory`, 합성 계정 A/B로 확인했다. 두 계정이 같은 프로젝트·키에 서로 다른 값을 저장한 뒤 API 컨테이너만 재시작하고 각자 조회했다. 각 계정은 자기 값만 복원했고, DB에 해당 키의 행 2개가 남았다. 운영 DB와 저장소 `.env`는 사용하지 않았다.
- **그래프 주입**: `POST /v1/remediation/answer`에서 인증·범위 해석·기억 조회·실제 LangGraph 작성기까지 연결한 테스트를 실행했다. PostgreSQL 체크포인터와 결정적 테스트용 모델 어댑터를 사용했다. A/B 작성기 입력에는 각자 기억만 포함됐고, 검증기 입력·응답·인용·체크포인트에는 기억 원문이 없었다. 인용은 별도 합성 검색 근거를 가리켰다. 외부 모델 호출과 답변 품질 평가는 하지 않았다.
- **저장소 삭제 범위**: `delete_project_memories` 직접 호출로 대상 사용자·프로젝트의 `project_context`만 삭제되고 다른 프로젝트 기억·계정 선호·다른 사용자의 기억이 보존되는 것을 확인했다. 이어 `delete_user_memories`로 해당 사용자의 잔여 기억을 삭제하고 다른 사용자의 기억이 유지되는 것을 확인했다.
- **테스트**: `origin/main@3638a8f` 기준에서 `tests/test_memory_isolation.py` 3건 통과. 이 가운데 삭제 검사는 저장소 메서드 수준이다.
- **미검증**: 프로젝트 삭제와 계정 삭제를 실제 수행하는 서비스 경로가 현재 저장소에 없다. 따라서 삭제 이벤트 뒤 기억이 지워지는 end-to-end 결과는 아직 확인되지 않았으며, 이 Spec과 G4-02를 완료로 판정하지 않는다.

## 2026-11-11 화면(업무 프로젝트) 경로

- **배경**: 화면은 비밀번호 세션으로 `/api/workflow/*`만 쓰고 JWT `/v1/memories`에 닿지 않는다. 화면 초안 생성(`graph_bridge` → `start_remediation`)은 이미 세션 사용자의 기억을 주입한다.
- **API**: `GET /api/workflow/memories`, `POST /api/workflow/memories`(Vercel 프록시가 PUT을 전달하지 않아 POST), `DELETE /api/workflow/memories/answer_preference/{key}`. 사용자는 세션 actor로만 정하고 검증은 `MemoryWriteRequest`를 그대로 쓴다.
- **결정: 화면 경로는 `answer_preference`만 다룬다.** 업무 프로젝트의 환경 정보(`technologies`, `standard_document`, `standard_edition`)가 `project_context`와 같은 사실을 담고, 버전 이력에 남고, 검토자와 공유되며, 초안 입력에 매번 들어간다. 같은 사실을 개인 기억에 따로 두면 어긋날 때 어느 쪽을 따를지 정해지지 않으므로 프로젝트 사실의 원본은 환경 정보 하나로 둔다. 화면 경로에서 `project_context` 저장·삭제는 422 `PROJECT_CONTEXT_USES_ENVIRONMENT`이고 목록에도 나오지 않는다. `/v1/memories`의 `project_context`는 업무 프로젝트를 쓰지 않는 API 사용자를 위해 유지한다.
- **삭제 연동**: 프로젝트·계정 삭제 서비스 경로를 추가할 때 `delete_project_memories`·`delete_user_memories`를 같은 흐름에서 호출한다(위 미검증 항목과 같음).
- **검증**: `tests/test_workflow_memory_api.py`(DB 대역)로 세션 사용자 격리, `project_context` 거절, 저장소 오류 코드, DELETE 출처 검사, 화면 초안 생성의 사용자별 주입을 확인한다. 실제 PostgreSQL과 배포 주소 확인은 남아 있다.

## AC (Given-When-Then)

**AC-01 · 저장과 조회**
- GIVEN: 사용자 A, 접근 가능한 프로젝트 P
- WHEN: `PUT /v1/memories`로 `project_context/language=Java` 저장 후 `GET`
- THEN: 항목이 1건 조회되고 `value`가 `Java`다

**AC-02 · 사용자 격리**
- GIVEN: 사용자 A가 기억을 저장한 상태, 사용자 B도 프로젝트 P에 접근 가능
- WHEN: B가 `GET /v1/memories?project_id=P`, A의 `key`로 `DELETE`
- THEN: GET은 빈 목록, DELETE는 404, A의 기억은 그대로 남는다

**AC-03 · 재시작 후 유지**
- GIVEN: A의 기억이 저장됨
- WHEN: 서버(앱 프로세스)를 새로 시작
- THEN: A의 `GET`이 같은 항목을 돌려준다. DB 컨테이너를 유지한 `docker compose restart api`로 실측한다

**AC-04 · 그래프 입력에 반영되고 인용은 아님**
- GIVEN: A의 기억 `language=Java`, 가짜 그래프·모델
- WHEN: A가 `POST /v1/remediation/answer`
- THEN: 역할 에이전트 입력에 `<memory>` 구간이 포함되고, 응답 `citations`에는 기억이 들어가지 않는다. B의 요청 입력에는 `<memory>` 구간이 없다

**AC-05 · 기억만으로 만든 claim은 검증 실패**
- GIVEN: 인용이 없는 claim(기억 내용만 담음)을 가진 초안
- WHEN: 검증 단계
- THEN: 기존 계약대로 `citation_ids`가 비어 있어 거부된다(회귀 방지 테스트)

**AC-06 · 거부 규칙**
- GIVEN: 비밀값 패턴을 담은 값, 300자 초과 값, 21번째 항목
- WHEN: `PUT`
- THEN: 각각 422이고 저장되지 않는다

**AC-07 · 저장소 장애 시 답변 지속**
- GIVEN: 기억 조회가 예외를 던지도록 주입
- WHEN: 답변 요청
- THEN: 기억 없이 답변이 진행되고 기억 API는 503을 반환한다

**AC-08 · 두 계정 시연(수동 E2E)**
- GIVEN: 평가용 계정 2개
- WHEN: 계정마다 다른 기억을 저장하고 같은 질문을 보냄
- THEN: 각 응답은 자기 기억만 반영한다. 실측 결과를 PR에 첨부한다

**AC-09 · 프로젝트 삭제 시 범위 보존**
- GIVEN: 계정 A에 프로젝트 P1·P2의 project_context와 계정 수준 answer_preference가 저장됨
- WHEN: P1이 삭제됨
- THEN: P1의 project_context만 삭제되고 P2의 기억과 answer_preference는 그대로 조회·사용된다

**AC-10 · 계정 삭제 시 전체 기억 삭제**
- GIVEN: 계정 A에 여러 프로젝트의 project_context와 answer_preference가 저장됨
- WHEN: 계정 A가 삭제됨
- THEN: A에 연결된 모든 기억이 삭제되고 다른 계정의 기억은 유지된다

**AC-11 · 기억 저장은 명시적이며 제한 정보를 제외**
- GIVEN: 사용자가 직접 저장을 요청하지 않은 대화 내용 또는 저장 금지 정보
- WHEN: 대화가 처리되거나 기억 저장을 요청함
- THEN: 자동 저장은 발생하지 않으며 저장 금지 정보는 거부되고 로그에도 남지 않는다
