# FastAPI 계정 저장
## Why
계정 HTTP Data API가 기존 DATABASE_URL 배포 경로와 분리되어 추가 비밀키가 필요하다.
## Goal
계정 조회·생성을 FastAPI PostgreSQL 경로 하나로 연결한다. 인증 제공자 교체와 기존 회원 자동 이전은 범위 밖이다.
## What
인증된 Worker가 짧은 수명의 계정 전용 토큰으로 본인 프로필을 조회·생성한다. 위조·만료·다른 용도 토큰은 거절한다. DB 장애는 503이다.
## How
AUTH_SECRET으로 HS256 서명, iss=secubridge-account-worker, aud=secubridge-account, sub=인증 사용자 ID, exp/iat 필수. 프로젝트·관리자 권한은 토큰에 부여하지 않는다. DATABASE_URL로 기존 sb_account_profiles를 사용하고 자동 DDL은 수행하지 않는다. 표시 이름만 본문에 허용한다.
## AC
Given 미인증 When 계정 요청 Then 401.
Given 계정 토큰 When 업무 API 요청 Then 거절.
Given 사용자 A/B When 조회 Then 본인 정보만 반환.
Given 중복 생성 When 등록 Then 기존 이름 보존.
Given DB 장애 When 요청 Then 503 및 내부 비밀 비노출.
