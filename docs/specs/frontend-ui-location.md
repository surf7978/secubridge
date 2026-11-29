## Why

- **페르소나·상황**: 프론트 화면과 배포를 관리하는 팀원이 화면 원본을 찾고 배포한다.
- **문제·측정 지표**: 화면 파일이 `backend/ui`에 있어 프론트 원본과 혼동된다. 화면 원본의 `backend/ui` 잔여 파일 수를 0으로 만든다.

## Goal

- 화면 원본 63개를 `frontend/ui` 안에서 기능별로 정리하고, 기존 화면 URL과 동작을 유지한다.
- **성공 기준**: 기존 `/demo`, `/login`, `/signup`, `/account`, `/admin`, `/approval` 및 정적 자산이 열리고 관련 검사 모두 통과한다.
- **Out of Scope**: 화면 디자인, 인증 계약, 운영 배포·DB, 과거 시안 변경.

## What

- **Happy Path**: 화면 파일을 기능별 폴더로 이동 → 서버와 빌드가 새 원본을 읽음 → 브라우저 URL은 기존대로 제공.
- **Edge Case**: 누락된 자산은 404, HTML 자산 직접 접근은 기존 차단 유지, 비밀 파일은 배포에서 제외, 상대 import·폰트 경로는 유지, 시안 파일은 현재 화면에서 참조하지 않으면 옮기지 않음.

## How

- `frontend/ui`를 단일 화면 원본으로 둔다. 기능별 디렉터리와 `asset-map.json`이 기존 평면 URL을 새 파일 위치에 연결한다.
- FastAPI의 `/demo/assets/{path}`와 HTML 라우트, Vercel 빌드, Cloud Run Docker 및 배포 허용 목록, 스테이징 스크립트를 같은 원본으로 변경한다.
- 기존 `frontend/account` 호스팅 코드는 그대로 둔다. 운영 배포는 수행하지 않는다.

## AC

- GIVEN 새 체크아웃 WHEN 빌드·서버 검사 실행 THEN 모든 화면·자산이 새 원본에서 제공되고 URL은 유지된다.
- GIVEN 이전 평면 자산 URL WHEN 모듈·CSS·폰트 요청 THEN 매핑된 새 파일이 제공된다.
- GIVEN 비밀 또는 허용하지 않은 확장자 WHEN 배포 파일 검사 THEN 제외된다.
- GIVEN 이전 시안 WHEN 현재 화면 참조 조사 THEN 참조되지 않는 시안은 배포 원본에 중복 복사하지 않는다.
