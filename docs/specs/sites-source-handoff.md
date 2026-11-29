# 실제 Sites 배포 원본 전달
## Why
팀 통합 배포 담당자는 현재 GitHub의 부분 모듈만으로 실제 Sites의 로그인 route·Worker·빌드 설정을 확인할 수 없다.
## Goal
실제 배포 v23과 동일한 커밋의 전체 추적 소스를 ZIP으로 전달하고 SHA-256을 제공한다. 비밀값·계정 데이터·운영 배포 변경은 제외한다.
## What
원본 커밋과 배포 버전을 확인하고 Git 추적 파일만 내보낸다. 팀 비공개 GitHub 저장소의 전달용 Release에 첨부하며 문서 PR에서 경로와 연결 지점을 안내한다.
## How
git archive로 원본 파일을 보존한다. .env·개발 인증·Git 설정·node_modules·DB 상태·빌드 산출물은 제외한다. 로그인·계정·승인 경로와 환경 변수 이름만 문서화하며 값은 복사하지 않는다. 기존 DB 스키마·인증·배포를 교체하지 않는다.
## AC
Given v23 배포 메타데이터 When 로컬 HEAD 비교 Then source commit이 일치한다.
Given ZIP When 파일별 해시 비교 Then 원본 Git blob과 모두 일치한다.
Given ZIP When 민감 경로 검사 Then 환경·인증·데이터 파일이 없다.
Given 팀 저장소 접근자 When 전달용 Release 접근 Then 원본 ZIP을 내려받을 수 있다.
