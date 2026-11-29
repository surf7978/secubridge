# 실제 Sites 배포 원본 소스

## 팀원 다운로드
- [Sites v23 원본 전달용 Release](https://github.com/aihuman-7th/proj3-d/releases/tag/sites-source-v23-20261105)
- 위 페이지의 `secubridge-sites-v23-source.zip`이 실제 Sites 원본이다.
- GitHub가 자동 제공하는 `Source code (zip)`은 팀 저장소 태그의 소스이며 Sites 원본 ZIP이 아니다.
- 팀 비공개 저장소 접근 권한으로 다운로드한다. Sites 편집 권한은 소스를 검토하는 데 필요하지 않다.

## 출처
- 공개 사이트: https://secubridge-team-demo.govlgh777.chatgpt.site
- Sites 프로젝트: `appgprj_6ae42440547881918f07b6317dedf483`
- 배포 버전: 23
- Sites 소스 커밋: `8a4b0c27651ad8627dcbba17c58d62e8fca97c58`
- 배포 ID: `appgdep_6aeaef7ad36c8191995e94ebc11ce47c`
- ZIP은 위 커밋의 Git 추적 파일 원본이다. #183~#188의 후속 수정은 섞지 않았다.
- Release 태그는 팀 저장소의 전달 기록이며 Sites 소스 커밋과 다르다.
- 원본 파일 수: 201개. ZIP SHA-256: `1a591a8359c436bdc4d875a61a539af7b285d199e3ed668ee1b090ded1ab2d16`.

## 실제 연결을 수정할 위치
| 역할 | 원본 ZIP 내부 경로 |
|---|---|
| 소개·로그인 상태별 CTA | `app/route.ts`, `server/landing-entry.mjs` |
| 코어 로그인 진입 | `app/account-entry/route.ts`, `app/account-entry/entry.html` |
| 본인 확인 버튼의 인증 이동 | `public/demo/assets/account-entry/connect.js` |
| 인증된 사용자 읽기·로그인/로그아웃 경로 | `app/chatgpt-auth.ts` |
| 기존 회원·신규 회원 분기 | `app/member-screen.tsx`, `server/account-entry-state.mjs` |
| 계정 조회·가입·이름 수정 API | `app/api/account/route.ts`, `server/account-handler.mjs` |
| FastAPI 주소·계정 JWT·요청 | `server/profile-store.ts`, `server/fastapi-profile-store.mjs` |
| 관리자 코드·쿠키 | `app/admin-auth.ts`, `app/api/admin/session/route.ts` |
| 업무 초안·승인 FastAPI 프록시 | `app/api/remediation/answer/route.ts`, `app/api/remediation/answer/[executionId]/approval/route.ts` |
| 실제 Worker 진입 | `worker/index.ts` |
| 빌드·의존성·호스팅 binding | `package.json`, `package-lock.json`, `vite.config.ts`, `.openai/hosting.json`, `scripts/` |
| 공개 자산 | `public/demo/assets/` |

## 서버 환경 변수와 인증 경계
- `FASTAPI_API_BASE_URL`: 현재 FastAPI 원점. profile 어댑터와 승인 프록시는 기존 Cloud Run 원점만 허용한다.
- `AUTH_SECRET`: 계정 Worker → FastAPI 계정 API 서명용. 서버끼리 같은 설정을 사용하며 값은 별도 비밀 관리에서 설정한다.
- `ADMIN_ACCESS_CODE`: 기존 관리자 코드 및 사용자에 묶인 관리자 쿠키 서명용. 값은 ZIP에 없다.
- `DATABASE_URL`: FastAPI의 기존 Supabase PostgreSQL 설정이다. 브라우저나 Sites ZIP으로 전달하지 않는다.
- 현재 본인 확인은 Sites 제공 ChatGPT 인증이다. Google OAuth client 설정이나 Google 로그인 callback은 현재 원본에 없다.
- `/signin-with-chatgpt`, `/signout-with-chatgpt`, `/callback`은 Sites 인증 프록시 제공 경로다.
- `oai-authenticated-*` 헤더는 해당 프록시가 검증하는 경계 안에서만 신뢰한다. 일반 공개 GCP 요청에서 이 헤더를 인증으로 인정하면 안 된다.
- Google 계정 등 팀 인증으로 변경할 때는 검증된 서버 세션으로 `getChatGPTUser`에 해당하는 어댑터와 로그인 이동 경로를 연결해야 한다.
- 관리자 쿠키와 업무 검토자 JWT는 별개다. 관리자 코드 입력이 업무 JWT를 발급하지 않는다.

## 실행·반영
Node >=22.13 환경에서 압축을 해제하고 `npm run install:ci`, `npm run build`를 실행한다.
로컬 `npm run dev`는 localhost 전용 모의 인증을 지원한다. 실제 외부 인증 성공 검증은 아니다.
기존 Sites에 반영하려면 해당 프로젝트의 수정 소스를 빌드한 뒤 Sites 배포 절차를 수행해야 한다.
팀 GitHub push만으로 기존 Sites 주소가 갱신되지는 않는다. GCP 통합 배포는 팀의 기존 파이프라인 담당자가 진행한다.
`db/`, `drizzle/`, `examples/d1/`은 원본에 남은 초기 D1 예시·스키마이며 사용자 DB 덤프가 아니다.
현재 계정 실행 경로는 FastAPI → PostgreSQL이다. 위 D1 예시를 운영 마이그레이션으로 실행하지 않는다.

## 검증 및 제외
배포 메타데이터의 커밋과 로컬 원본 커밋을 대조했다. ZIP 파일별 원본 일치와 민감 경로 제외를 검사했다.
환경 변수 값, 사용자 계정, DB 파일, 업로드, 로그, Git 인증, node_modules, dist는 포함하지 않는다.
ZIP SHA-256과 파일 수는 같은 Release의 `source-manifest.json`에서 확인한다.
ZIP을 해제한 원본으로 기존 의존성을 사용한 Vinext 빌드가 통과했다. 새 환경의 의존성 설치는 별도 확인 대상이다.
원본 승인 프록시의 Worker redirect 처리는 #187에서 보완했다. 원본을 검토한 뒤 관련 후속 PR도 함께 확인한다.
실제 로그인·승인·Google 계정 연결·재배포는 이번 전달 작업에서 수행하지 않는다.
