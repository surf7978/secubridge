# FastAPI 계정 PostgreSQL 연결
계정 Worker의 profile-store.ts → fastapi-profile-store.mjs → FastAPI /v1/account/profile → DATABASE_URL → public.sb_account_profiles 순서로 저장한다.

Worker에는 기존 FastAPI와 동일한 AUTH_SECRET을 서버 비밀값으로 설정한다. FASTAPI_API_BASE_URL은 기존 Cloud Run 주소를 사용한다. SUPABASE_URL과 SUPABASE_SERVICE_ROLE_KEY는 이 경로에서 필요하지 않다.

Worker는 인증에서 얻은 사용자 ID로 수명 30초의 계정 전용 JWT를 서명한다. FastAPI는 발급자·대상·서명·만료·최대 수명을 검증한다. 프로젝트 권한은 부여하지 않는다. 기존 업무 JWT 검증은 계정 토큰을 거절한다.

기존 테이블과 데이터는 보존한다. 기존 D1 가입 정보 자동 이전은 포함하지 않는다. 앱 시작 시 테이블을 생성하지 않는다. 공개 배포에는 Worker 서버 파일 반영과 FastAPI 배포가 모두 필요하다. 실제 로그인 통합 검증 전 운영 연결 완료로 간주하지 않는다.

검증 기록: Python 전체 310 passed / 2 skipped, 실제 PostgreSQL에 FastAPI 계정 라우터를 연결해 저장·조회·중복 이름 보존·사용자 분리·본문 ID 위조 거절을 확인했다. 테스트 레코드는 롤백했다. 기존 Sites 앱에 서버 파일을 반영한 production build가 통과했다. 공개 FastAPI 계정 엔드포인트는 아직 404이며 현재 실행 환경에 GCP CLI/배포 인증이 없어 배포하지 않았다. 공개 Worker도 연결 전 상태를 보존했다. 동결 평가셋 무변경 확인, 검색 평가 재측정 미실행.
