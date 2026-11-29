# G4 로그인·격리 및 운영 검증 — 2026-11-10 KST

검토 기준은 11월 10일에 다시 가져온 팀 `main`의 `c63ba8a`다. 저장소 코드, 합성 사용자로 실행한 로컬 시험, 공개 운영 상태 응답을 구분한다.

## 스크린샷 1 · 완료한 요구 항목

| 요구 항목 | 판정 | 확인한 내용 |
|---|---|---|
| Store namespace (G4) | 됨 | PostgreSQL `user_memories`를 사용자·프로젝트 단위로 분리한다. 전용 DB에서 교차 조회·삭제 차단과 체크포인트의 기억 본문 제외를 확인했다. |
| FastAPI 엔드포인트 | 됨 | 계정 프로필, 기억, 조치 답변·승인, 업무 프로젝트, 상태 확인 경로와 OpenAPI 오류 스키마를 확인했다. |
| 오류 응답 규약 | 됨 | 최상위 `code` 계약과 [오류 코드표](API_ERRORS.md)를 확인했다. 프로젝트 범위 밖 승인 요청은 실행을 조회하기 전에 동일한 `403 PROJECT_FORBIDDEN`을 반환했다. |
| Compose 정식 기동 | 됨 | 새 로컬 복제본 `c63ba8a`에서 `.env`와 모델 API 키 없이 첫 `/health` HTTP 200까지 **79.510초**가 걸렸다. `/docs`와 `/scaffold/status`도 HTTP 200을 반환했다. |

## 스크린샷 2 · 확보한 산출물

| 산출물 | 판정 | 확인한 내용 |
|---|---|---|
| [`auth.py`](../backend/auth.py) | 됨 | 업무 JWT와 프로젝트 권한을 검증하는 기존 코드. 운영 평가 계정 로그인은 아래에 별도로 기록했다. |
| [`memory.py`](../backend/memory.py) | 됨 | 사용자·프로젝트별 기억 저장·조회·삭제 구현과 로컬 격리 시험을 확인했다. |
| Compose 기동 기록 | 됨 | 아래 **Compose 재측정 (G2)**에 기준 커밋, 시작·응답 시각, 측정 조건과 결과를 기록했다. |
| 오류 응답 규약 | 됨 | 저장소 `docs/API_ERRORS.md`에 HTTP 상태별 기본 코드와 로그인·격리·승인에 쓰는 주요 코드를 정리했다. |

## 운영에서 추가 확인할 항목

| 항목 | 판정 | 확인 범위와 남은 검증 |
|---|---|---|
| 로그인 (G4) | 부분 | Sites 로그인·Google 계정 연결 코드를 합성 시험으로 확인했다. 운영 평가 계정 2개로 공개 Sites에 로그인해 Cloud Run 업무 요청까지 이어지는지 확인한다. |
| 사용자별 thread (G4) | 부분 | 프로젝트·실행 단위 승인 체크포인트를 로컬 PostgreSQL에서 재시작 후 복원했다. 운영 계정 2개로 프로젝트 접근 제한과 권한 있는 검토자의 재개를 확인한다. |
| Supabase 연결 | 부분 | [기존 운영 스키마 적용 기록](specs/g1-sites-auth-api-contract.md)과 Cloud Run 상태 API의 `connected` 응답이 있다. 운영 계정으로 합성 대화·기억을 저장하고 대상 DB의 행과 재접속 후 복원 결과를 대조한다. |

Store namespace의 구현 판정은 `됨`이다. 운영 계정 2개의 기억 격리 시연은 G4 운영 증빙으로 남아 있다.

## Cloud Run 운영 상태 확인

11/10 앞선 공개 점검에서 `/health`, `/docs`, `/scaffold/status`가 모두 HTTP 200을 반환했다. 사용자가 10:35:57 KST에 공개 [상태 API](https://proj3-d-179014930688.asia-northeast3.run.app/scaffold/status)를 다시 확인한 JSON 기록은 아래와 같다.

| HTTP | 서비스 상태 | DB 체크포인터 | 승인 저장소 |
|---:|---|---|---|
| 200 | `WORKFLOW_CONFIGURED` | `connected` | `connected` |

공개 상태 응답으로 서비스가 보고한 연결 상태를 확인했다. 배포 리비전, 운영 계정별 접근 결과, 운영 DB의 테스트 행 저장과 재접속 후 복원은 별도 증빙이 필요하다.

## 로그인과 저장 경로

- 공개 Sites에서 ChatGPT 계정으로 로그인하고 등록된 프로필을 읽는다. Google OAuth는 이미 로그인한 Sites 사용자에게 Google 계정을 연결해 팀 검토 권한을 판단하는 별도 경로다. FastAPI의 [`auth.py`](../backend/auth.py)는 업무 JWT를 검증하고, [`account.py`](../backend/account.py)는 계정 프로필 전용 토큰을 검증한다.
- Sites의 업무 서버 라우트는 세션으로부터 신원을 확인한 뒤 서버에서 단기 토큰을 발급한다. [게이트웨이](../frontend/account/server/workflow-gateway.mjs), [Google 계정 연결](../frontend/account/server/google-link.mjs), [백엔드 명세](specs/g1-sites-auth-api-contract.md)에 역할이 나뉜다.
- 배포된 Sites 서버와 Cloud Run의 인증 설정은 운영 로그인 시연에서 확인한다. 검증 기록에는 설정의 적용 여부와 응답만 남긴다.
- [프로젝트 승인 정책](../backend/workflow/graph_bridge.py)은 `OWNER_ONLY`와 `TEAM_REVIEW`를 구분한다. [승인 체크포인트 키](../backend/graph/checkpointing.py)와 [장기 기억](../backend/memory.py)은 서로 다른 저장 단위다. 승인 이력은 생성자와 승인자를 분리하고, 프로젝트 공유 승인에 개인 기억이 섞이지 않는지 따로 시험한다.

## 로컬 실행 기록

- Node `account-auth`, `google-link`, `account-fastapi-store` 합성 시험 16건 통과. 신규/기존 계정 분리, 콜백 상태·세션 일치, 계정용·업무용 토큰 분리를 확인했다.
- Python `google_identity`, `google_link`, `graph_bridge_authorization`, `account_api`, `memory_isolation`, `api_error_contract`, `approval_concurrency` 38건 통과·2건 건너뜀. 첫 실행은 Windows 격리 환경에서 로컬 소켓을 열지 못해 중단됐고, 로컬 HTTP 시험 권한으로 재실행했다. 건너뛴 2건은 전용 PostgreSQL이 필요한 기억 시험이다.
- 합성 실행 ID 두 개로 범위 밖 프로젝트 승인 핸들러를 호출했다. 그래프 객체 없이도 두 건 모두 동일한 `403 PROJECT_FORBIDDEN`이어서 체크포인트를 조회하기 전에 거절함을 확인했다.
- 별도 로컬 PostgreSQL 16에서 [기억 격리](../tests/test_memory_isolation.py), [프로세스 재시작 후 승인 재개](../tests/test_postgres_approval_resume.py), [업무 PostgreSQL 통합](../tests/test_workflow_postgres.py)을 실행해 **15건 통과, 건너뜀 0건**을 확인했다. 앞서 건너뛴 기억 시험 2건도 포함된다. 업무 스키마 마이그레이션 5개, 프로젝트·사용자별 데이터 분리, 팀 승인 정책, 승인 재개와 중복 결정 처리를 합성 계정·로컬 DB에서 검증했다.

### Compose 재측정 (G2)

| 항목 | 결과 |
|---|---|
| 기준 | 새 로컬 Git 복제본, 팀 `main`과 같은 `c63ba8a`, Docker Engine 29.7.2 / Compose 5.5.0 |
| 조건 | `.env` 없음, 데모 모드, 별도 Compose 프로젝트와 새 DB 볼륨. 기존 이미지가 있는 환경에서 DB·Python 베이스 레이어 다운로드 및 API 이미지 새 빌드 포함 |
| 시작 | 2026-11-10 10:12:13.667 KST, `docker compose -p proj3d-g4-smoke-20261110 up -d` 직전 |
| 첫 정상 응답 | 10:13:33.174 KST, `/health` HTTP 200과 `status=ok`. 경과 **79.510초** |
| 추가 확인 | `/docs`, `/scaffold/status` HTTP 200. `WORKFLOW_CONFIGURED`, `demo_replay`, 데모 기록 `ready`, 컨테이너 모델 API 키 미설정 |
| 사용자 재측정 | 같은 `c63ba8a`에서 `.env` 없이 첫 `/health` 200까지 **9.95초**. API 빌드 단계가 `CACHED`였고 API는 `Up`, DB는 `healthy`였다. |
| 범위 | 키 없는 데모 기동과 상태 경로를 확인했다. 데모의 인증은 미설정이고 체크포인터는 메모리 모드였다. 시험 컨테이너는 종료했다. |

## 운영 시연에서 남길 기록

1. 평가 계정 A와 B로 각각 로그인한다. 실행 시각(KST), Sites 주소, Cloud Run 리비전 또는 커밋, 계정 표시용 별칭 A/B, 로그인과 프로필 조회 결과를 남긴다.
2. A가 합성 프로젝트에 기억을 저장하고 로그아웃 후 재조회한다. B는 같은 키를 조회·수정·삭제해도 A의 기억을 볼 수 없어야 한다. 응답 코드, 반환 건수, 재로그인 후 결과를 기록한다.
3. 승인 권한이 없는 B로 A의 비공개 프로젝트와 없는 프로젝트를 요청해 두 응답을 비교한다. 팀 검토 권한을 가진 테스트 계정은 승인 전용으로 같은 실행을 이어받고, 새 답변 생성이나 승인 중복이 없는지 확인한다.
4. 승인된 운영 시험에서만 합성 프로젝트와 기억을 저장한다. 서버 경로에서 받은 시험 식별자로 운영 PostgreSQL의 대응 행을 조회하고, 재접속 후 복원과 일치하는지 확인한다. 기록에는 행 개수, 상태, 시각만 남긴다.

공개 주소와 기존 DB 적용 증거는 [배포 문서](DEPLOYMENT.md) 및 [G1 명세](specs/g1-sites-auth-api-contract.md)에 있다. 이번 단계에서 운영 평가 계정 생성, OAuth 설정 변경, 운영 DB 쓰기 및 외부 모델 호출은 수행하지 않았다.
