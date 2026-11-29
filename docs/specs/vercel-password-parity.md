# Vercel 계정 화면과 관리자 기능 동기화

## Why
프론트 배포 담당자가 최신 `main`을 수동 배포해도 로컬 대시보드의 관리자 메뉴와 문구가 빠져 팀원이 다른 화면을 보게 된다. 배포 산출물의 필수 요소를 빌드 검사로 확인한다.

## Goal
Vercel 빌드 대시보드에 로컬의 계정·관리자 진입 요소 4개와 계정용 스타일·파비콘을 포함하고, 관리자 세션을 기존 API 프록시로 전달한다. 실제 Vercel 배포와 새 인증 방식은 범위 밖이다.

## What
로그인 후 대시보드에 프로필·관리자 권한 관리·회원 활동 기록이 보이고, 관리자 인증 뒤 승인 화면으로 이동한다. 관리자가 아니면 회원 활동과 승인 링크는 숨긴다. 쿠키가 없거나 잘못됐으면 관리자 권한을 부여하지 않는다.

## How
`scripts/build_vercel_preview.mjs`에서 `backend/password_site.py`의 대시보드 치환과 같은 결과를 생성한다. `frontend/vercel-project/api/proxy.js`는 기존 `/api/password/*` 경로를 유지하면서 세션에 묶인 `__Host-sb_admin` 쿠키만 추가로 중계한다. 변경 요청은 Vercel 호스트와 같은 브라우저 Origin을 검사한 뒤 그대로 GCP에 전달한다. GCP의 `PASSWORD_AUTH_ORIGIN`도 그 Vercel 원점과 일치해야 한다. `/api/workflow/*` 변경 요청의 `WorkflowGuard`도 `base_url`(프록시 뒤에서는 Cloud Run 주소) 외에 `PASSWORD_AUTH_ORIGIN`을 허용 원점으로 받는다. `/admin`은 기존 GCP 화면으로 rewrite한다. 비밀값과 회원 데이터는 산출물에 포함하지 않는다.

## AC
- Given 최신 대시보드 원본 When Vercel 산출물을 만들면 Then 로컬과 같은 계정·관리자 메뉴, 스타일, 파비콘이 포함된다.
- Given 정상 세션·관리자 쿠키 When 관리자 API를 호출하면 Then 두 쿠키가 백엔드에 전달된다.
- Given 잘못된 관리자 쿠키 When API를 호출하면 Then 요청이 거부된다.
- Given 관리자 쿠키 발급·해제 When 프록시가 응답하면 Then `Set-Cookie`가 브라우저로 전달된다.
- Given Vercel 원점에서 관리자 인증이나 로그아웃을 요청하면 When 프록시가 검증 후 전달하면 Then GCP는 같은 원점을 받아 403 원점 오류를 내지 않는다.
- Given Vercel 원점에서 업무 프로젝트를 만들면 When 프록시가 전달하면 Then GCP `WorkflowGuard`는 `ORIGIN_REJECTED`를 내지 않는다.
- Given 다른 원점에서 변경 요청을 보내면 When 프록시가 검사하면 Then GCP 호출 없이 403으로 거부한다.
