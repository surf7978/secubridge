# 일반 로그인 공개 연결 상태 (2026-11-09 KST)

## 실제 적용
- 사용자가 GCP API 배포, Supabase 계정 구조 적용, 기존 공개사이트 연결을 명시적으로 요청했다.
- Supabase에 `sb_password_accounts`, `sb_password_sessions`, `sb_password_limits`를 트랜잭션으로 생성했다. 기존 `sb_account_profiles` 행 수·내용 해시가 적용 전후 동일했다. RLS와 anon·authenticated의 직접 SELECT 차단을 확인했다.
- 실행 중이던 GCP 이미지 digest `f676e948c88eaec51a9d073dee2a2a86293b17218ef96714abce3accd8772bef`에 로그인 모듈만 추가했다. main 전체를 재배포하지 않았다.
- Cloud Build `2a60c39b-c7b1-4e64-8fa0-e35680e6a3af` 성공. 새 이미지 digest `96d9a6f36d444d9999e19007b278fbc2b8eb92e5e84644ee0aa9ec0f2e0760e6`.
- Cloud Run 후보 리비전 `proj3-d-00029-gen`, 태그 `password-login`을 배포했다.
- 기존 서비스 트래픽 100%는 `proj3-d-00027-tf2`에 유지했다. 후보는 기본 트래픽 0%이며 태그 URL로만 검증했다. IAM 공개 정책과 기존 Secret을 변경하지 않았다.
- 후보 API와 로그인 확인 주소: https://password-login---proj3-d-npjhzxlslq-du.a.run.app/login

## 실제 검증
- 후보 주소에서 Chrome으로 가입, 사용 가능한 아이디 확인, 틀린 비밀번호 거절, 로그인, 대시보드, 새로고침, 내 계정, 로그아웃, 비로그인 대시보드 차단을 실행했다.
- Secure·HttpOnly·SameSite 쿠키와 실제 Supabase의 비밀번호 해시 저장을 확인했다.
- 생성한 검증용 계정과 세션만 제거했다. 기존 계정은 보존했다.
- 로컬 PostgreSQL 기반 Python 테스트 25개, Sites 전달 스크립트 테스트 2개, 프록시 Node 테스트 4개 통과. 전체 Python 회귀·LLM 평가 재측정은 미실행.

## 기존 Sites 공개주소의 남은 반영
- 기존 주소: https://secubridge-team-demo.govlgh777.chatgpt.site
- 이 대화의 도구 목록에는 Sites 원본 조회·수정 자격 증명 발급·저장·배포 도구가 제공되지 않았다. 따라서 기존 주소를 변경했다고 보고하지 않는다.
- HTTP 조회에서 기존 Sites `/login`과 `/api/password/me`는 403을 반환했다. 이 결과만으로 기존 사이트의 접근 설정이나 기능 상태를 확정하지 않는다.
- `frontend/account/server/password-proxy.mjs`와 계정·대시보드 라우트는 Sites와 GCP를 동일 원점 쿠키로 연결한다. Sites의 플랫폼 인증 헤더나 플랫폼 쿠키는 GCP로 전달하지 않는다.
- `scripts/stage_password_auth.py`는 최신 Sites 원본 체크아웃에 필요한 파일만 반영하고 기존 대시보드 HTML을 보존한다. 원본의 기존 빌드·의존성으로 검사한 뒤 같은 Sites 프로젝트와 공개 범위를 유지해 배포해야 한다.

```powershell
.\.venv\Scripts\python.exe scripts/stage_password_auth.py --stage tmp/current-sites-source
```

실제 최신 Sites 원본이 준비된 경우에만 실행한다. package.json·대시보드가 없는 폴더를 만들어 원본으로 취급하지 않는다. 기존 사이트에 배포한 뒤에는 해당 주소에서 같은 가입·로그인 흐름을 다시 검증해야 한다.

## 운영 연결 범위
아이디 계정은 `password:<uuid>` 업무 신원을 사용한다. 기존 ChatGPT 계정·프로젝트와 자동 연결하지 않으며, 관리자·팀 IAM 승인 권한을 자동 부여하지 않는다. Google·네이버·계정 복구·이메일 인증은 연결하지 않았다. 후보 리비전은 명시된 이미지와 기존 서버를 사용하므로 변경된 업무 기능을 모두 검증했다는 뜻이 아니다.

이전 로컬 전용 문서는 당시 상태의 기록이다. Supabase와 GCP의 현재 상태는 이 문서를 기준으로 확인한다.
