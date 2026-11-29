# Vercel·GCP·Supabase Preview 연결

## Why
- **페르소나**: SecuBridge 평가 계정으로 G4 시연을 준비하는 팀원
- **상황**: 초기 Vercel 후보는 다른 소유자 workspace였다. 사용자는 본인 계정의 새 프로젝트를 선택했다.
- **문제**: 새 Vercel URL에서 로그인 세션과 프로젝트 데이터가 기존 GCP·Supabase 경로에 연결되는지 확인할 필요가 있다.
- **지표**: 화면·API 같은 origin 통신, DB 자격 증명의 GCP 경계 유지.

## Goal
- **목표**: Vercel에 대시보드와 요청 프록시를 배포하고, 인증·업무 데이터를 GCP 후보 revision과 기존 Supabase로 전달한다.
- **완료 기준**: 새 Vercel alias에서 로그인 UI·API 응답이 확인되고 GCP 운영 트래픽 및 Supabase schema가 그대로 유지된다.
- **범위 밖**: 기존 Vercel 이전, 커스텀 도메인, GCP 운영 traffic 전환, schema migration, 평가 비밀번호 생성·변경.

## What · Happy Path
1. 사용자가 새 Vercel URL에서 `/login`을 연다.
2. Vercel이 `/demo`와 workflow marker가 포함된 클라이언트를 제공한다.
3. 로그인·계정·업무 API는 같은 Vercel origin을 사용한다.
4. Vercel Function이 제한된 API 경로와 session cookie를 GCP 후보 tag로 전달한다.
5. GCP는 기존 `DATABASE_URL` Secret을 통해 Supabase를 사용한다.

**Edge cases**
| 경우 | 처리 |
|---|---|
| `GCP_API_ORIGIN` 누락 | API `GCP_API_NOT_CONFIGURED`로 실패시킨다. |
| 잘못된 Origin·marker·경로 | Function 검증으로 거부하고 GCP 운영으로 우회하지 않는다. |
| 비로그인 workflow 요청 | 인증 오류를 반환한다. |
| 실제 계정 쓰기 | 평가 계정 확인 전 가입·프로젝트·workflow mutation을 하지 않는다. |

## How
- Vercel Hobby와 GitHub 조직 저장소 제한에 따라 Vercel API로 수동 배포한다. 빌드 스크립트는 UI 계정 asset 참조만 바꾼 `demo.html`을 만든다.
- Vercel `GCP_API_ORIGIN`의 Production/Preview 값은 비밀이 아닌 GCP revision 43 tag 주소다.
- `/api/:path*` rewrite는 경로를 `__sb_path`로 보존해 `/api/proxy.js`에 전달한다. Function은 password/workflow 경로, same-origin mutation, marker, JSON 본문, host-only cookie를 검증·전달하고 no-store 응답을 반환한다.
- 로그인·계정·승인 페이지와 일반 asset은 GCP tag로 rewrite한다. 대시보드 HTML과 marker workflow client는 Vercel에서 제공한다.
- GCP tag는 production revision 37과 기존 Secret 참조를 쓰고 traffic 0%로 유지한다. 브라우저/Vercel에는 Supabase URL·DB 비밀번호·service role key를 두지 않는다.
- 실제 계정 로그인, DB read/write, 두 계정 기억 분리와 workflow 재개는 평가 계정 제공 후 확인한다.

## Acceptance
- **AC-01**: `/demo`가 Vercel HTML과 동일 origin assets를 반환한다.
- **AC-02/03**: API는 GCP 후보로 전달되고 유효한 session cookie에서 서버 사용자 ID를 사용한다.
- **AC-04**: Vercel에 Supabase 자격 증명이 없고 GCP Secret 참조가 유지된다.
- **AC-05**: Vercel 새 alias 배포 후 GCP production traffic과 기존 Vercel project는 변하지 않는다.
