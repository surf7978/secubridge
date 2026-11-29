# FastAPI 오류 코드표

공개 FastAPI API는 HTTP 상태와 최상위 `code`를 함께 반환한다. 예를 들어 미인증 응답은 HTTP 401과 `{"code":"AUTHENTICATION_REQUIRED"}`다. 워크플로가 조건을 다시 묻는 경우 `questions` 같은 계약된 보조 정보가 같은 수준에 붙을 수 있다. 입력값·토큰·예외 원문은 오류 본문에 포함하지 않는다.

모든 HTTP 응답(성공·오류 모두)에는 서버가 요청마다 새로 만든 32자리 hex `X-Request-ID` 헤더가 붙는다. 클라이언트가 같은 이름의 헤더를 보내도 쓰지 않는다. 처리되지 않은 500 오류는 서버 로그 `unhandled_api_error`에도 같은 `request_id`를 남기므로, 사용자가 전달한 헤더 값으로 로그를 찾을 수 있다. 오류 본문에는 `message`·`request_id`를 넣지 않는다(조 결정 D1, 2026-11-12). 구현은 [요청 ID 미들웨어](../backend/request_id.py)와 [시험](../tests/test_request_id.py)이다.

## 공통 HTTP 오류

| HTTP | 기본 `code` | 의미 |
|---:|---|---|
| 400 | `INVALID_REQUEST` | 요청 형식이 잘못됨 |
| 401 | `AUTHENTICATION_REQUIRED` | 유효한 인증이 필요함 |
| 403 | `FORBIDDEN` | 요청에 필요한 권한이 없음 |
| 404 | `NOT_FOUND` | 요청 경로나 대상이 없음 |
| 405 | `METHOD_NOT_ALLOWED` | 해당 HTTP 메서드를 지원하지 않음 |
| 409 | `CONFLICT` | 요청과 현재 상태가 충돌함 |
| 413 | `REQUEST_TOO_LARGE` | 요청 크기 한도를 넘음 |
| 415 | `UNSUPPORTED_MEDIA_TYPE` | 지원하지 않는 본문 형식 |
| 422 | `INVALID_REQUEST` | 요청 필드 검증 실패 |
| 429 | `RATE_LIMITED` | 요청 한도를 넘음 |
| 500 | `INTERNAL_SERVER_ERROR` | 내부 처리 실패 |
| 502 | `BAD_GATEWAY` | 연결된 구성 요소의 처리 실패 |
| 503 | `SERVICE_UNAVAILABLE` | 필요한 서비스가 준비되지 않음 |

## 로그인·격리·승인에 쓰는 주요 코드

| HTTP | `code` | 발생 조건 |
|---:|---|---|
| 401 | `JWT_INVALID`, `ACCOUNT_TOKEN_INVALID`, `GOOGLE_IDENTITY_INVALID` | 각 인증 경로가 전달된 토큰을 검증하지 못함 |
| 403 | `PROJECT_FORBIDDEN` | 토큰에 요청 프로젝트의 범위가 없음. 실행을 조회하기 전에 반환함 |
| 403 | `REVIEWER_ROLE_REQUIRED` | 조치 답변을 승인·반려할 역할이 없음. 실행을 조회하기 전에 반환함 |
| 403 | `PROJECT_ACCESS_DENIED`, `GCP_TEAM_MEMBERSHIP_REQUIRED` | Sites 업무 정책이 접근을 허용하지 않거나 Google 계정의 팀 자격이 확인되지 않음 |
| 403 | `EXECUTION_FORBIDDEN` | 조회된 체크포인트의 저장 프로젝트와 요청 프로젝트가 일치하지 않음 |
| 404 | `EXECUTION_NOT_FOUND`, `MEMORY_NOT_FOUND`, `PROFILE_NOT_FOUND` | 권한을 확인한 범위에 실행, 기억 또는 프로필이 없음 |
| 409 | `DRAFT_ID_MISMATCH`, `APPROVAL_NOT_PENDING`, `DECISION_ALREADY_RECORDED` | 초안이 현재 실행과 다르거나 승인 단계·기존 결정과 충돌함 |
| 409 | `APPROVAL_IN_PROGRESS`, `GRAPH_OPERATION_IN_PROGRESS` | 같은 실행이나 그래프 작업이 처리 중임 |
| 409 | `GRAPH_OUTCOME_UNKNOWN`, `GRAPH_OPERATION_ABANDONED` | 결과가 불명확하거나 운영자가 작업을 종료함. [복구 절차](WORKFLOW_OPERATION_RECOVERY.md) 참조 |
| 422 | `EXECUTION_ID_INVALID`, `PROJECT_CONDITIONS_REQUIRED` | 실행 ID 형식이 틀렸거나 업무 조건 입력이 더 필요함 |
| 502 | `WORKFLOW_STATE_UNAVAILABLE` | 체크포인트 조회 중 장애 발생 |
| 503 | `ACCOUNT_STORAGE_UNAVAILABLE`, `AUTH_BRIDGE_NOT_CONFIGURED`, `GOOGLE_LINK_NOT_CONFIGURED`, `GCP_MEMBERSHIP_UNAVAILABLE` | 저장소·인증 설정 또는 팀 권한 확인 서비스 이용 불가 |

프로젝트 범위 밖 승인 요청은 존재하는 실행과 없는 실행 모두 조회 전에 `403 PROJECT_FORBIDDEN`을 반환한다. 실행 조회 뒤 반환되는 `403 EXECUTION_FORBIDDEN`은 조회된 상태가 요청 프로젝트와 어긋나는 방어 경로다. 승인 응답의 상태 비교는 같은 인증·프로젝트 조건에서 수행한다.

## 저장소 503의 원인 로그

응답 본문은 위 코드만 돌려준다. 원인은 서버 로그에 `db_error code=<응답 코드> kind=<원인> error_type=<예외 이름> sqlstate=<SQLSTATE 또는 ->` 한 줄로 남긴다. 예외 문구에는 호스트·계정명·SQL 값이 들어갈 수 있어 남기지 않는다([분류기](../backend/db_errors.py)).

| `kind` | 뜻 |
|---|---|
| `POOLER_MAX_CLIENTS` | Supabase 풀러 연결 한도 초과(`EMAXCONNSESSION`) |
| `TOO_MANY_CONNECTIONS` | DB 자체 연결 한도 초과(SQLSTATE 53300) |
| `POOL_TIMEOUT` | 앱 연결 풀에서 연결을 얻지 못함 |
| `CONNECT_TIMEOUT`, `CONNECTION_REFUSED`, `CONNECTION_CLOSED`, `DNS_FAILED` | DB까지 연결하지 못함 |
| `AUTH_FAILED`, `DATABASE_NOT_FOUND` | 접속 정보가 맞지 않음 |
| `UNDEFINED_TABLE`, `UNDEFINED_COLUMN` | 마이그레이션 누락 |
| `SERVER_SHUTDOWN`, `SERVER_STARTING`, `SERIALIZATION_FAILURE`, `DEADLOCK`, `QUERY_CANCELED` | DB 재시작·동시성·취소 |
| `SQLSTATE_<코드>`, `OTHER` | 위에 없는 원인 |

대상은 비밀번호 로그인·프로필·활동 기록·관리자 화면의 503, 계정 API의 `ACCOUNT_STORAGE_UNAVAILABLE`, 사용자 기억의 `MEMORY_STORE_UNAVAILABLE`이다.

구현과 검증은 [공통 처리기](../backend/api_errors.py), [API 명세](specs/api-contracts.md), [오류 응답 시험](../tests/test_api_error_contract.py)을 따른다.
