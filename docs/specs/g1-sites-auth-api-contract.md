# G1 Sites 인증·업무 API 연결 및 배포 기준

## Why

평가자가 기존 Sites 주소에 로그인한 뒤 실제 업무 프로젝트, 근거, LangGraph 초안·승인과 결과서를 이어서 사용해야 한다. 현재 공개 배포는 여전히 기존 `showcase` 모드다. 이 브랜치의 변경은 실제 Sites 원본 소스에 연결되었으며, GitHub 전달·팀 배포와 운영 설정 적용은 별도다.

## Goal

- Sites 진입 주소를 유지하고 업무 기록은 기존 PostgreSQL에 저장한다.
- 실제 초안 생성과 승인·재개는 기존 LangGraph 경로를 재사용한다.
- 사용자는 기존 `DATABASE_URL`과 그 DB 역할을 유지하기로 결정했다. 그래프의 문장·인용은 그대로 보여주고 결과서에 빠진 구조화 필드는 담당자가 직접 입력한다.
- 사용자는 팀원 전원에게 승인 권한을 주고, GCP 프로젝트 IAM 권한 목록을 팀원 기준으로 사용하기로 결정했다. 사이트 사용자와 Google 계정은 Google 계정 연결로 확인한다. 코드 경로와 운영 스키마는 적용했으나 OAuth client 설정은 아직 없다.
- 평가용 계정으로 하나의 합성 SQL 삽입 지적사항을 입력부터 결과서까지 수행하고, 새로고침과 재시작 후 본인 기록을 조회한다.
- G1 연결 계약과 배포 기준 식별이 범위다. 자동 배포, 모델·프롬프트 변경, 평가셋 변경, 자동 보안 재검사 도입은 범위 밖이다.

## 구현 상태 (2026-11-05)

- 이 브랜치에는 실제 Sites 세션 게이트웨이, Google OIDC 계정 연결, PostgreSQL 저장, 팀 IAM 검토 정책, 기존 LangGraph 생성·승인·반려 연결과 실패 후 동일 요청 복구를 구현했다.
- `frontend/account/app/dashboard.html`은 `live` 모드다. 공개 Sites 배포본은 아직 이전 `showcase` 화면일 수 있으므로, PR 병합·Sites 팀 배포 전에는 변경을 사용할 수 없다.
- Supabase 기준 스키마와 계정 연결·팀 승인·일회성 토큰·그래프 작업 테이블을 운영 DB에 적용했다. Supabase OAuth client 설정은 아직 없다.
- GCP의 Google OAuth consent screen/client는 확인 당시 미구성이었다. 지원 이메일은 사용자 결정에 따라 `surf7978@gmail.com`으로 정했다. 클라이언트 생성·보안키 발급·Sites/Cloud Run 비밀 설정은 아직 하지 않았다.
- 테스트는 합성 사용자·오프라인 합성 에이전트·로컬 임시 PostgreSQL로만 실행했다. 실제 OAuth, 실제 모델 호출, 실제 Sites·운영 DB 시나리오는 검증하지 않았다.

## 기준 확인 (2026-11-05, KST)

| 대상 | 확인된 값 | 한계 |
|---|---|---|
| GitHub `origin/main` | `ac46a9574016b0c934101fe02215ca9c71c8e746` (PR #190 병합) | 조회 시점의 값이며 배포된 커밋이라는 뜻은 아니다. |
| 로컬 기준 | 작업 브랜치 기준 `357e84bfdb1730f4d5eb39a035b54c765e563fb9`; 조회 시 `origin/main`보다 4개 커밋 뒤 | 변경 적용 뒤 최신 `origin/main`과 통합할 예정이다. |
| Cloud Run | 프로젝트·서비스 `proj3-d`, `asia-northeast3`, 준비된 리비전 `proj3-d-00019-9qn`, 트래픽 100%; 생성 2026-11-04 17:29:14 KST | 리비전에서 소스 커밋은 확인하지 못했다. 상태만으로 기능 정상이나 GitHub 일치를 뜻하지 않는다. |
| Sites | `https://secubridge-team-demo.govlgh777.chatgpt.site`에서 로그인한 사용자와 합성 미리보기 화면을 앞선 브라우저 확인에서 관찰 | 현재 연결된 Sites 목록에 대상이 없어 프로젝트 ID·배포 버전·원본 커밋·소유 계정은 확인하지 못했다. 호스팅 소스와 이 저장소의 일치는 미확인이다. |

Cloud Run의 현재 GCP 서비스 URL은 `https://proj3-d-npjhzxlslq-du.a.run.app`이다. 기존 코드가 허용하는 `https://proj3-d-179014930688.asia-northeast3.run.app`도 `/health`에서 200을 반환했지만, 이 관찰만으로 동일 리비전이라고 판정하지 않는다. 이 표는 관찰 시점의 기준이며 배포 전에 다시 대조한다.

해당 리비전의 이미지 digest는 `sha256:8b8abdfd25b19ee520a8071924103f59bba70b8e20025f836a330f7bc85e38d7`이다. 이미지 digest만으로 Git 커밋을 추정하지 않는다.

서비스 리비전 설정의 비밀이 아닌 명시적 환경값은 `DEMO_MODE=0`, `DEEP_AGENT_ENABLED=0`, `MULTI_AGENT_ENABLED=1`이다. `WORKFLOW_LLM_ENABLED`는 확인한 환경변수 목록에 명시되지 않았다. 이는 설정 조회 결과이며 실제 모델 호출이나 통합 기능 성공을 확인한 것은 아니다. Sites의 `showcase` 화면 모드와 백엔드의 `DEMO_MODE`는 서로 다른 설정이다. 조회에 사용된 활성 GCP 계정은 `surf7978@gmail.com`이다.

## What

### 현재 연결과 목표 연결

현재 공개 Sites의 `showcase`는 합성 데이터만 반환하며 실제 `/api/workflow` 쓰기를 차단한다. 로컬 소스의 계정 서버에는 계정 전용 토큰으로 FastAPI `/v1/account/profile`을 호출하는 코드가 있으나, 실제 Sites 배포본에서 이 코드가 사용되는지는 미확인이다. 업무 API는 `workflow_identity_provider`가 없으면 503이고, 기본 업무 저장소는 로컬 SQLite다. LangGraph 질문·승인 API는 별도 경로와 인증 계약을 가진다.

2026-11-05 재확인: 로그인된 공개 Sites 화면의 DOM에는 `secubridge-workflow-mode=showcase`가 있고 업무 저장 버튼은 비활성화되어 있다. 이 PR의 Sites 원본 소스는 같은 메타를 `live`로 변경하고 같은 출처 `/api/workflow` 서버 경로를 붙였다. 공개 배포본은 팀원이 Sites 원본에서 빌드·배포한 뒤 확인해야 한다. 비로그인 상태의 기존 프로젝트 목록 GET은 HTTP 404였으며 로그인 세션 API 동작을 뜻하지는 않는다.

목표 경로는 `브라우저 → Sites 세션 확인 및 서버 업무 게이트웨이 → Cloud Run 인증·권한 검사 → 기존 PostgreSQL 및 LangGraph`다. 동일한 사용자·업무 프로젝트·실행·초안·업무 버전을 각 경계에서 연결한다. `showcase` 해제는 이 경로와 접근 통제가 검증된 뒤에만 적용한다.

### 사용자 시나리오

1. 평가자는 Sites에서 ChatGPT 계정으로 로그인하고 본인의 업무 프로젝트를 연다.
2. 환경과 합성 지적사항을 저장하고 공식 근거를 검색한다.
3. 기존 LangGraph 질문 경로로 초안을 생성하고 근거와 `pending_approval` 상태를 확인한다.
4. 사용자가 실제 수정·재검사 증빙을 등록하고 해당 버전의 초안을 승인 또는 반려한다. 미실시와 사용자 제공 증빙을 자동 검사 성공으로 표시하지 않는다.
5. 준비 검사를 거쳐 결과서를 저장·다운로드하고 새로고침 후 같은 기록을 확인한다.

## How

### 신원과 권한 경계

- Sites 서버는 신뢰 가능한 세션에서 사용자 subject를 얻는다. 브라우저가 보낸 사용자 ID·역할·프로젝트 목록이나 외부에서 임의로 넣은 신원 헤더를 권한 근거로 사용하지 않는다.
- Sites와 Cloud Run 사이에는 짧은 수명의 업무 전용 서버 간 인증을 둔다. 발급자·수신자·서명 알고리즘·키 보관 및 교체·만료·시계 오차·재사용 방지 방식을 구현 전에 확정하고 양쪽에서 검증한다. 계정 전용 `secubridge-account` 토큰을 업무 토큰으로 재사용하지 않는다.
- Sites 서버용 게이트웨이와 백엔드 검증기는 별도 `WORKFLOW_BRIDGE_SECRET`, HS256, 발급자 `secubridge-sites-workflow`, 수신자 `secubridge-workflow`, 30초 유효시간과 PostgreSQL 일회성 `jti` 소비 기록을 사용한다. 계정의 `AUTH_SECRET`과 같은 키는 거절한다. 신뢰된 Sites 세션·프로필을 실제 라우트에 연결했다. Cloudflare Worker·Cloud Run 운영 비밀값은 아직 설정하지 않았다.
- 백엔드는 검증된 subject와 프로젝트 소유권·정책을 바탕으로 `workflow_identity_provider`와 LangGraph의 `AuthenticatedPrincipal`을 구성한다. `TEAM_REVIEW` 프로젝트는 링크된 직접 IAM 팀원만 조회할 수 있고, 검토자는 승인·반려만 할 수 있다. 기존 `OWNER_ONLY` 데이터의 정책은 유지한다.
- Google 계정 연결과 GCP 프로젝트 IAM 목록을 승인자 판정에 사용한다. 2026-11-05 확인한 `proj3-d` 프로젝트 직접 정책에는 사람 사용자 4명과 서비스 계정이 있다. 서비스 계정을 사이트 사용자로 취급하지 않는다. IAM 조건·상위 리소스 상속·그룹 구성원 처리 범위는 검증 전이며, 목록 조회가 불가능하면 승인 가능하다고 추정하지 않는다.
- Sites의 user ID를 업무 사용자 식별자로 유지하고, Google 계정 소유는 검증된 Google ID 토큰의 subject로 별도 연결한다. Google 이메일은 IAM과 대조하고 영구 식별자로 사용하지 않는다. OAuth state·nonce·PKCE는 로그인된 Sites 세션에 묶는다. 운영 OAuth client가 미구성이라 실제 로그인은 아직 확인하지 않았다.
- Google ID 토큰 검증기와 프로젝트 IAM 조회기를 업무 경로에 연결했다. 서명·발급자·대상 클라이언트·시각·nonce·이메일 검증 여부를 검사한다. IAM 조회는 Cloud Run 실행 서비스 계정으로 이뤄지며 필요한 프로젝트 IAM 조회 권한은 읽기 전용 정책에서 확인했다. 현재 개인 `user:`의 무조건부 직접 바인딩만 판정하고 서비스 계정·그룹·조건부·상위 상속은 제외한다. 조회 실패는 승인으로 간주하지 않는다. IAM 변경 반영은 GCP 정책 전파를 따른다.
- 기존 승인 API는 `project_checkpoint_config`로 프로젝트와 실행 ID에 따라 체크포인트를 찾고, 그래프 상태에는 최초 생성자의 범위를 보관한다. 다른 팀원이 생성자의 초안을 승인할 때 서버는 프로젝트·실행·초안 연결과 팀원 권한을 검증하고 실제 승인자 식별값을 별도 기록해야 한다. 클라이언트가 생성자나 검토자 역할을 임의 지정하게 해서는 안 된다.
- 변경 요청에는 같은 출처와 CSRF 방어를 적용하고, 인증·프로젝트 권한·요청 크기·입력 형식을 검사한다. 비밀키·세션·업무 토큰은 브라우저 저장소, URL, 로그에 남기지 않는다. 출처별 CORS 허용이나 브라우저 전달 ID만으로 인증을 대신하지 않는다.
- 기존 로그인·계정 프로필은 유지한다. Sites 서버 라우트와 세션 API는 원본 소스에 연결했으며 배포 뒤 실사용 세션 확인이 남아 있다.

### API와 상태 연결

| 경계 | 계약 |
|---|---|
| 브라우저 → Sites | 같은 출처 세션으로 업무 API를 호출한다. 미인증은 401, 권한 없음은 403으로 처리하고 실패를 저장 성공으로 표현하지 않는다. |
| Sites → Cloud Run | 허용된 경로·메서드만 전달하고 서버에서 검증 가능한 업무 신원을 붙인다. 요청·응답의 비밀값과 본문을 로그에 복사하지 않는다. 타임아웃과 중복 요청 처리 방식을 지정한다. |
| 업무 프로젝트 | `/api/workflow/projects` 및 프로젝트별 조회·작업·자료 다운로드는 검증된 actor와 프로젝트 권한을 필수로 한다. 기존 `expected_version`과 요청 키·본문 해시의 충돌 방어를 유지한다. |
| 생성 | 기존 `POST /v1/remediation/answer`의 `project_id`, `task`, `finding_text`, 선택 코드와 관련 옵션을 사용한다. 서버 응답의 `execution_id`, `draft_id`, 상태와 실제 출처를 업무 버전에 연결한다. `no_result`·오류는 승인 가능한 초안으로 만들지 않는다. 현재 그래프 응답은 `claims`·`citations` 중심이고 업무 `Proposal`은 `reason`·`after_code` 등 별도 필수 필드를 요구한다. 두 형식은 자동으로 동일하지 않으므로 누락된 필드를 추정해 채우지 않는다. |
| 승인·재개 | 기존 `POST /v1/remediation/answer/{execution_id}/approval`에 해당 `project_id`, `draft_id`, 명시적 `approved`를 전달한다. 서버가 현재 실행·초안·사용자·프로젝트·버전을 대조한다. 업무 버전 기록은 그래프 승인 이력 확인 뒤 저장한다. PostgreSQL 작업 예약과 동일 요청 복구로 중복 호출을 막고, 브라우저 탭 세션은 불명확한 결과를 동일 요청 ID로 확인한다. |
| 결과서 | 실제 업무 버전·연결된 초안 및 승인·출처·재검사 상태를 표시한다. 미확인 출처와 사용자 제공 증빙은 그 상태를 유지한다. 다운로드에도 동일한 권한 검사를 적용한다. |

현행 계정 토큰은 계정 프로필 전용이고, LangGraph 토큰은 프로젝트 범위가 필요하다. 서로의 검증기를 무조건 공유하거나 기존 토큰에 브라우저가 프로젝트 권한을 추가하지 않는다. `401` 인증 실패, `403` 접근 거부, `409` 버전·중복 충돌, `503` 미구성·저장소 장애는 구분해 전달한다.

그래프 작업의 `409 GRAPH_OUTCOME_UNKNOWN`은 자동 재호출 금지를 뜻하며, 동일 request ID와 본문으로 checkpoint 복구를 시도한 뒤 운영자 확인 절차를 안내한다. `409 GRAPH_OPERATION_ABANDONED`는 종료된 operation이므로 같은 request ID를 재사용할 수 없다.

### 저장·운영 및 배포 경계

- PostgreSQL 구현은 `WORKFLOW_STORE=postgres`일 때 별도 `g1_workflow` 스키마를 사용한다. 마이그레이션은 자동 실행하지 않는다. 격리된 로컬 PostgreSQL에서 저장·사용자 분리·경합·첨부·결과서와 오프라인 합성 LangGraph 연결을 확인했다.
- 2026-11-05 기존 `DATABASE_URL`이 Cloud Run과 같은 DB·역할임을 확인하고, 운영 Supabase에 새 `g1_workflow` 스키마와 `wf_projects`, `wf_versions`, `wf_artifacts`, `wf_requests`를 단일 트랜잭션으로 추가했다. 네 테이블의 RLS 활성화와 `anon`·`authenticated`의 스키마 사용 및 프로젝트 조회 권한이 없음을 확인했다. 합성 행 삽입은 롤백 후 미잔류를 확인했다. 기존 스키마·행은 변경하지 않았다. 마이그레이션 파일 SHA-256: `903995bc4c1fe2db21749fc95607d6ea74d62fcac958e034e0379fecf0657894`.
- `supabase/migrations`의 기준 스키마와 후속 3개 마이그레이션을 2026-11-05 기존 `DATABASE_URL` 대상에 단일 트랜잭션으로 적용했다. 결과는 `wf_projects`, `wf_versions`, `wf_artifacts`, `wf_requests`, `wf_google_links`, `wf_graph_operations`, `wf_bridge_tokens` 7개 테이블이며 모두 RLS가 켜져 있고 `anon`·`authenticated`에는 `g1_workflow` 사용 권한이 없다. 프로젝트 정책 제약은 `OWNER_ONLY`와 `TEAM_REVIEW`를 허용한다. 기존 프로젝트·업무 데이터는 변경하지 않았다.
- 연결된 Supabase 관리 도구는 대상이 아닌 비활성 프로젝트만 보였고 대상 DB 접속이 되지 않았다. 사용자 결정에 따라 저장소 `.env`의 기존 `DATABASE_URL`을 사용해 스키마를 적용했다. 대상 DB에는 `supabase_migrations.schema_migrations` 이력 테이블이 없어 적용 결과를 그 이력에 등록하지 않았다. 현재 DB 역할은 RLS를 우회할 수 있으므로 사용자 분리는 서버의 신원·정책 검사에 의존한다. 운영 사용자 A/B 격리는 아직 실사용으로 검증하지 않았다.
- Sites 게이트웨이는 등록된 세션 subject만 업무 JWT로 서명하고 허용 경로만 Cloud Run에 전달한다. JavaScript 발급과 Python 검증의 호환성을 합성 요청으로 확인했고, 실제 Sites 세션이나 Cloud Run 배포 통합은 검증하지 않았다.
- 사용자 수정 후 과거 승인과 검사를 현재 버전에 재사용하지 않는다. 로그에는 실행 ID·프로젝트 식별자·상태·버전 등 필요한 요약만 남기고 비밀값과 민감 원문은 제외한다.
- 설정 존재와 실제 연결 성공을 구분한다. 업무 모델 활성 조건(`WORKFLOW_LLM_ENABLED`, `WORKFLOW_LLM_MODEL`, 공급자 설정 및 데모 모드)을 확인한다. 설정값 자체는 문서에 기록하지 않는다.
- 기존 `proj3-d` 서비스의 접근 범위·사양·환경 설정을 조회해 변경안을 대조하고, 승인된 커밋·리비전·트래픽·복구 경로를 기록한 뒤 배포한다. GitHub 자동 배포 설정은 이 작업 범위가 아니다.
- G1-02 배포는 구 리비전의 workflow 트래픽을 먼저 drain/차단한 뒤 additive migration을 적용한다. migration이 기존 `STARTED`를 `RECOVERY_REQUIRED`로 격리하므로 새 리비전이 전체 트래픽을 처리할 때까지 구 리비전으로 요청을 보내지 않는다.

## AC

| Given | When | Then |
|---|---|---|
| 유효한 Sites 세션 | 본인 프로젝트 조회·생성 | 검증된 동일 사용자와 프로젝트 범위로 Cloud Run 업무 API가 처리한다. |
| 미로그인·만료·위조·계정 전용 토큰 | 업무 API 요청 | 적절한 오류로 거절하며 데이터가 바뀌지 않는다. |
| 사용자 A의 프로젝트 | 사용자 B가 조회·변경·승인·다운로드 | 권한 없이 접근할 수 없다. |
| 실제 업무 데이터 입력 | 저장 후 새로고침·서버 재시작 | 동일 사용자에게 동일 버전과 이력이 복원된다. |
| 합성 SQL 지적사항 | 근거 검색 및 LangGraph 생성 | 실제 검색 출처와 실행 ID가 연결되고 근거 부족·실패가 정직하게 표시된다. |
| `pending_approval` 초안 | 올바른 프로젝트·실행·초안·버전으로 승인 또는 반려 | 기존 LangGraph 경로를 재개하고 한 번의 일관된 결과와 이력을 남긴다. 잘못된 ID·오래된 버전은 거절한다. |
| 재검사 미실시 또는 사용자 증빙 | 준비 검사·결과서 | 자동 재검사 성공으로 승격하지 않고 출처와 미확인 상태를 표시한다. |
| 검증한 통합 리비전 | 평가 계정으로 핵심 시나리오 수행 | URL·리비전·시각과 비밀을 제외한 증거가 남으며 입력부터 결과서까지 이어진다. |

## G1-02 — 그래프 작업 실패 복구

### Why

그래프 호출 전에 기록한 `STARTED`가 실패·프로세스 종료 후 남으면 같은 프로젝트의 새 작업을 막는다. 그래프 checkpoint와 업무 PostgreSQL은 하나의 원자적 트랜잭션이 아니므로 실패 시점의 결과가 불명확할 수 있다. 무조건 재실행은 중복 생성·승인·반려를 만들 수 있다.

### Goal

- 실패한 operation이 영구 `STARTED` 잠금으로 남지 않는다.
- 미실행이 확인된 경우 같은 request ID와 execution ID로만 재시도한다.
- 결과가 불명확하면 자동 재실행하지 않고 `RECOVERY_REQUIRED`로 표시해 운영자가 감사 가능한 방식으로 해결한다.
- 다른 request ID의 후속 작업은 안전한 미실행 실패가 정리된 뒤 진행할 수 있다. 미해결 operation은 명시적인 오류와 운영자 복구 경로를 제공한다.

### What

- `COMPLETE`와 `STALE`의 기존 동작을 유지한다.
- `FAILED_RETRYABLE`은 graph 호출 전 실패가 확인된 operation에 사용한다.
- `RECOVERY_REQUIRED`는 graph 호출이 시작된 뒤 결과를 확정할 checkpoint를 찾지 못한 operation에 사용한다.
- `ABANDONED`는 운영자가 graph/승인 이력을 대조해 효과를 정리한 뒤 사유와 함께 종료한 operation이다.
- 같은 request ID·본문 해시의 재요청은 완료 checkpoint를 먼저 복구한다. `RECOVERY_REQUIRED` 상태에서 checkpoint가 불명확하면 graph를 다시 호출하지 않는다.
- 운영자 복구는 외부 API/UI를 추가하지 않고 내부 절차로 수행한다. 재시도 결정은 미적용을 확인한 경우에만 허용하며, 해결자는 사유를 기록한다.
- 운영자 실행 절차와 기본 dry-run 명령은 [`docs/WORKFLOW_OPERATION_RECOVERY.md`](../WORKFLOW_OPERATION_RECOVERY.md)에 둔다. 원격 DB 변경은 `--allow-remote`와 명시적 `--apply`가 함께 있어야 한다.

### How

- operation 예약과 graph 호출 시작을 구분해 저장한다. `graph_call_started_at`이 비어 있는 abandoned reservation만 자동으로 재시도 가능 상태로 전환한다.
- graph 호출 시작 시점을 업무 DB에 커밋한 뒤 graph를 호출한다. graph checkpoint 복구와 업무 상태 커밋은 같은 프로젝트의 advisory lock 아래 직렬화한다. PostgreSQL row transaction은 graph/LLM 호출 동안 열어 두지 않는다.
- 예외 이후에는 동일 execution ID의 checkpoint를 확인한다. 유효한 결과가 있으면 업무 snapshot과 `COMPLETE`를 한 트랜잭션으로 기록한다. 결과를 확인할 수 없으면 `RECOVERY_REQUIRED`로 기록한다.
- 후속 mutation은 미실행 reservation을 `FAILED_RETRYABLE`로 정리할 수 있지만, 호출 시작 후 미해결 상태는 완료·안전 재시도·운영자 종료 중 하나로 해결될 때까지 차단한다.
- operation row에는 현재 상태, 마지막 실패 코드, graph 호출 시작·복구 필요 시각을 보존한다. 운영자 수동 해결은 민감한 prompt/응답 원문 없이 operation ID, 상태 전이, 해결자, 사유, 시각을 별도 이벤트로 기록한다.

### AC

| Given | When | Then |
|---|---|---|
| graph 호출 전 커밋된 `STARTED`, `graph_call_started_at` 없음 | 프로세스가 종료되고 같은 프로젝트의 후속 요청이 도착 | 이전 operation이 `FAILED_RETRYABLE`로 바뀌며 후속 작업은 진행한다. |
| 같은 request ID와 본문 해시의 retryable operation | 동일 요청 재시도 | 기존 execution ID를 재사용해 한 번 실행하고 성공하면 `COMPLETE`가 된다. |
| graph 호출 시작 후 유효한 checkpoint가 존재 | 동일 요청 재시도 | graph를 재호출하지 않고 checkpoint 결과를 업무 snapshot에 복구한다. |
| graph 호출 시작 후 유효한 checkpoint가 없음 | 동일 또는 다른 요청 도착 | 자동 graph 재호출은 없고 operation은 `RECOVERY_REQUIRED`이며 명시적 복구 안내가 제공된다. |
| `RECOVERY_REQUIRED` operation | 운영자가 미적용을 확인하고 재시도 또는 효과 정리 후 포기 처리 | 같은 operation의 상태와 해결 이력이 기록되고 프로젝트 잠금은 안전하게 해제된다. |
| 동일 request ID에 다른 본문 해시 | 요청 재전송 | `IDEMPOTENCY_KEY_REUSED`로 거절한다. |

## 남은 배포 게이트

1. 최신 `origin/main` 기준 PR을 검토·병합하고, 기존 Sites 호스팅 소스에 `python scripts/stage_account_ui.py --stage ...`로 변경을 전달해 팀원이 자체 빌드·배포한다.
2. GCP OAuth consent screen/client를 `surf7978@gmail.com` 지원 이메일로 구성하고 실제로 연결할 IAM 팀원을 테스트 사용자에 추가한다. Sites callback URI는 `https://secubridge-team-demo.govlgh777.chatgpt.site/api/google-link/callback`이다. Sites·Cloud Run 런타임에 별도 비밀을 설정한다.
3. Cloud Run의 `WORKFLOW_STORE=postgres`, `GCP_TEAM_PROJECT_ID`, OAuth client ID와 서비스 계정 정책 조회 권한을 구성하고 배포한다. 기존 DB에 Supabase migration ledger가 없으므로 팀의 향후 스키마 이력 운영 기준을 정한다.
4. 실제 모델/검색 구성과 호출 예산을 확인한 뒤 합성 평가 계정으로 로그인, 저장·새로고침, 근거, 초안, 팀원 승인·반려, 결과서까지 검증한다. 이 작업은 실제 LLM 호출을 실행하지 않았다.
