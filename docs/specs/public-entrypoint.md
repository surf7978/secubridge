# D0 공개 진입점·Cloud Run 배포 준비
## Why
다른 사람이 배포 주소의 기본 경로를 열었을 때 404 대신 서비스 준비 상태를 확인해야 한다.

## Goal
- GET /는 안내 HTML 200, /health와 /docs는 기존 동작 유지.
- Docker 기본 8000, Cloud Run이 제공하는 PORT 환경변수 수용, 0.0.0.0 바인딩.
- 프로젝트 proj3-d, 서비스 proj3-d, 서울 asia-northeast3를 배포안으로 준비.
- Out of Scope: 이번 준비 작업의 실제 업로드·공개 배포·결제/IAM 변경·DB·모델·로그인 구현.

## What
기본 주소 → 서비스 안내 → API/상태 확인.
최종 서비스 기능이나 G1 충족을 안내 화면으로 위장하지 않는다.
배포 전 프로젝트·결제 계정·업로드 파일 목록·공개 범위·비용 설정을 확인한다.

## How
- 기존 main.py에 정적 HTML 진입점 추가. 사용자 입력을 HTML에 삽입하지 않는다.
- Docker는 exec uvicorn과 PORT 환경변수를 사용한다.
- .gcloudignore/.dockerignore는 Dockerfile, 필수 backend Python 코드·requirements, data/README만 포함한다.
- .env·가상환경·Git·평가 정답/기록·업로드·코퍼스·원본 이미지·캐시는 기본 배포에서 제외.
- scripts/deploy_cloud_run.py는 기본 미리보기. --execute를 명시해야 실제 배포한다.
- 초기 배포는 빈 API 서비스다. 로컬 compose의 Postgres는 이번 Cloud Run 서비스에 포함하지 않는다.

## AC
| Given | When | Then |
|---|---|---|
| 서비스 기동 | GET / | 200 HTML, 업무 API 인증 안내와 모델·DB 상태 확인 안내, `/health`, `/docs`, `/scaffold/status` 링크 |
| 기존 API | /health, /docs, /scaffold/status | 기존 응답 유지 |
| 로컬/Cloud Run | 컨테이너 시작 | PORT 지정 또는 기본 8000 사용 |
| 배포 패키지 | 업로드 목록 검사 | 허용 파일만 포함, 민감/평가/원문 파일 제외 |
| 미리보기 실행 | --execute 없음 | 배포·API 활성화·외부 업로드 없음 |
| 실제 배포 | 사용자 실행 후 외부 브라우저 접근 | 발급된 HTTPS 기본 주소와 /health 확인, 별도 기록 |

공개 접근은 D0 준비용 서비스에 한정한다. 실제 민감 자료를 받는 업무 API는 인증 구현 전 공개하지 않는다.
