# G1 Sites 소스 전달·배포 준비

## 지금 반영한 소스

- `frontend/account/app/api/workflow/[...path]/route.ts`는 Sites 세션과 등록 프로필을 확인하고, 서버 전용 업무 토큰으로 Cloud Run의 `/api/workflow`에 전달한다.
- `frontend/account/app/api/google-link`는 기존 Sites 로그인을 유지하면서 Google 계정을 한 번 연결한다. Google OAuth state·nonce·PKCE는 현재 Sites 사용자 세션에 묶고, Cloud Run에서 Google ID와 GCP 프로젝트 IAM 구성원을 확인한다.
- `frontend/account/app/dashboard.html`의 업무 작업 공간은 실제 서버 API를 사용한다. 나머지 대시보드 예시 항목은 샘플임을 계속 표시한다.
- PostgreSQL 업무 기록과 기존 LangGraph 생성·승인·반려는 Cloud Run 서버에서 처리한다. 팀 검토 프로젝트는 Google 계정을 연결한 직접 IAM 사용자만 승인할 수 있다.
- 결과 유실에 대비해 생성·승인·반려 요청 ID와 입력을 현재 브라우저 탭 세션에 잠시 보관한다. 복구 버튼은 동일 요청을 보내 이미 저장된 그래프 결과만 확인한다.

이 저장소는 Sites 원본 저장소를 교체하지 않는다. 검토된 소스를 PR로 전달하고 기존 Sites 빌드·배포 절차에 맞춰 팀원이 반영한다. 여기의 코드 변경만으로 공개 사이트나 Cloud Run이 바뀌지는 않는다.

## Sites 호스팅 소스에 반영

검토된 기존 Sites 소스를 `tmp/sites-g1-integration-stage`에 준비한 다음:

```powershell
python scripts/stage_account_ui.py --stage tmp/sites-g1-integration-stage
```

이 스크립트는 계정 앱·서버 소스와 공개 정적 자산을 덮어쓴다. `dashboard.html`도 이 과정에서 `live` 모드로 바뀐다. 기존 Vinext/Sites 설정과 의존성은 대상 체크아웃의 것을 사용한다. `.env`, 계정·DB 값, 배포 설정은 복사하지 않는다.

그 후 Sites 원본 저장소에서 자체 타입 검사·빌드·배포 절차를 실행한다. 배포 뒤에는 기존 Sites 주소에서 로그인, 새로고침 후 업무 프로젝트 조회, 초안 생성, 팀원 승인·반려, 결과서 출력까지 실제 계정으로 확인한다.

## 배포 전에 필요한 구성

### Google OAuth

GCP `proj3-d`의 현재 OAuth 클라이언트와 동의 화면은 미구성 상태다. 지원 이메일은 사용자 선택에 따라 `surf7978@gmail.com`으로 정한다.

- OAuth 동의 화면 이름: `SecuBridge` (표시 이름 제안)
- 사용자 유형: 개인 Gmail 계정을 포함하는 `외부`
- 테스트 사용자: 실제 연결할 GCP IAM 팀원의 Google 계정 주소를 등록
- 승인된 리디렉션 URI: `https://secubridge-team-demo.govlgh777.chatgpt.site/api/google-link/callback`
- Sites 런타임 비밀값: `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET`, `GOOGLE_LINK_STATE_SECRET`, 기존 `AUTH_SECRET`, 새 `WORKFLOW_BRIDGE_SECRET`, `FASTAPI_API_BASE_URL`
- Cloud Run 설정: 같은 OAuth client ID, `GCP_TEAM_PROJECT_ID=proj3-d`, 별도 `WORKFLOW_BRIDGE_SECRET`, `WORKFLOW_STORE=postgres`, 기존 `DATABASE_URL`

`GOOGLE_LINK_STATE_SECRET`와 `WORKFLOW_BRIDGE_SECRET`는 각각 별도 무작위 값이어야 하며 `AUTH_SECRET`과도 같으면 안 된다. 비밀값은 Git이나 채팅에 넣지 않고 각 호스팅 런타임의 비밀 설정에 저장한다. OAuth client 생성·비밀값 입력·배포는 아직 실행하지 않았다.

### PostgreSQL 스키마

기존 `DATABASE_URL` 대상 운영 DB에는 기준 스키마와 Google 링크·`TEAM_REVIEW` 정책·그래프 예약 및 일회성 토큰 테이블까지 4개 migration을 단일 트랜잭션으로 적용했다. `g1_workflow`에 7개 테이블이 있고 모두 RLS가 켜져 있으며 `anon`·`authenticated`에는 스키마 사용 권한이 없다. Supabase 관리 도구가 실제 DB 프로젝트를 열지 못해 기존 `DATABASE_URL` 직접 연결로 반영했다. 대상 DB에는 Supabase migration ledger가 없어 적용 이력을 별도로 기록하지 않았다.

### Cloud Run 접근

현재 Cloud Run 서비스 URL은 `https://proj3-d-npjhzxlslq-du.a.run.app`이며, 코드에서 기존에 허용한 `https://proj3-d-179014930688.asia-northeast3.run.app`도 읽기 전용 `/health` 확인에서 200을 반환했다. URL 호스트가 둘 다 응답한다는 사실만으로 같은 리비전이라고 단정하지 않는다. 배포 때 Cloud Run 서비스의 실제 URL을 대조한다.

Cloud Run 실행 서비스 계정의 IAM 정책 조회 권한은 프로젝트 정책에서 확인했다. 이 확인은 실제 Google 계정 연결이나 런타임 IAM 호출 성공을 대신하지 않는다. 코드는 현재 직접 `user:` 구성원만 처리하며 그룹·조건부·상위 리소스 상속은 승인 대상으로 보지 않는다.

## 검증·미완료 범위

- PostgreSQL 테스트는 새 로컬 임시 DB에 적용한 스키마와 합성 데이터만 사용한다.
- Google OAuth 및 IAM 판정 테스트는 검증기·응답을 대역 처리한다. 실제 OAuth 화면이나 실사용 계정으로 로그인하지 않았다.
- 실제 LangGraph 그래프는 오프라인 합성 에이전트로 생성, 팀원 승인, 반려 결과 복구를 검증한다. 실제 LLM·검색·트레이싱 요청은 실행하지 않았다.
- 이 PR은 Sites 호스팅 프로젝트를 직접 편집·배포하지 않는다. Sites 원본 저장소에서 팀원이 빌드·배포하고, 사용자 계정으로 핵심 시나리오를 확인해야 G1 운영 검증이 완료된다.
