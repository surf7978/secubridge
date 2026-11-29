# 기존 공개 Sites와 일반 로그인 API 연결

## Why
사용자가 기존 공개주소에서 ChatGPT 계정 없이 가입하고 로그인한 뒤 현재 대시보드를 사용해야 한다.

## Goal
동일 원점 프록시와 서버 대시보드 세션 검사를 연결한다. 기존 업무 데이터·관리자 권한·대시보드 본문 디자인 변경은 범위 밖이다.

## What
공개 `/login`, `/signup`, `/account`는 로그인 API 서버가 제공하는 화면을 전달한다. 가입·로그인·로그아웃은 동일 원점 `/api/password`로 요청하고 세션 쿠키를 사이트 호스트에 유지한다. 세션 검증 후 기존 대시보드 HTML을 제공한다.

## How
- GCP 후보 리비전 URL을 `PASSWORD_API_BASE_URL`로 설정할 수 있다. 검증된 태그 URL을 기본값으로 제공하며 기존 GCP 운영 트래픽은 유지한다.
- 프록시는 사용자 Origin·JSON 변경 요청을 검사한 후 검증된 서버 원점으로 Origin을 바꾼다. 플랫폼 쿠키·인증 헤더·브라우저 Authorization은 전달하지 않고 `__Host-sb_session` 쿠키만 전달한다.
- 대시보드 HTML은 Sites 원본을 유지하면서 계정 표시 스크립트만 교체한다. 기존 API 권한 검사는 GCP 서버에서 수행한다.
- 기존 Sites 원본 체크아웃을 tmp에 연 후 전용 스테이징 스크립트로 반영한다. 실제 공개 소스 접근·배포 도구가 없으면 반영 완료로 보고하지 않는다.

## AC
- Given 다른 Origin의 변경 요청 When 프록시에 도달하면 Then 403으로 거절하고 서버로 전달하지 않는다.
- Given 유효한 로그인 응답 When 프록시가 전달하면 Then Secure·HttpOnly 쿠키를 보존하고 Domain이 있는 쿠키는 거절한다.
- Given 미인증 세션 When 대시보드에 접근하면 Then 로그인 화면으로 이동한다.
- Given 인증된 세션 When 대시보드에 접근하면 Then 기존 대시보드 본문을 유지한다.
- Given 운영 데이터베이스 적용 승인 When 신규 계정 테이블을 적용하면 Then 기존 프로필을 보존하고 anon·authenticated 직접 조회를 차단한다.
