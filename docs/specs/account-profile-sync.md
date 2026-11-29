# 공개 계정 저장 경로 동기화
## Why
공개 사이트의 프로필 수정과 Worker 리다이렉트 처리 수정이 main에 없어 팀 배포에서 이름 수정·계정 조회가 회귀한다.
## Goal
본인 프로필 PATCH와 리다이렉트 거절을 테스트한다. DB 스키마·인증 방식·배포 변경은 제외한다.
## What
가입은 기존 이름을 보존하고 수정은 인증된 본인 이름만 바꾼다. 미등록은 404, 저장소 장애는 실패로 응답한다.
## How
공개 소스의 FastAPI 어댑터와 handler를 복원한다. fetch redirect=manual로 3xx를 실패 처리한다. 기존 AUTH_SECRET과 DATABASE_URL을 사용하며 운영 DB에 DDL을 실행하지 않는다.
## AC
Given 인증된 본인 When PATCH Then 본인 이름만 변경된다.
Given 미등록 계정 When PATCH Then 404이며 계정이 생성되지 않는다.
Given 외부 출처·타인 ID·잘못된 입력 When 변경 Then 거절한다.
Given upstream 302 When 계정 조회 Then 이동하지 않고 실패한다.
