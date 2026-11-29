# 공개 승인 UI 자산 복원
## Why
공개 사이트의 승인 스타일·프록시 호출·관리자 코드 UI가 저장소에 없다.
## Goal
공개 사이트에서 사용 중인 3개 자산을 보존한다. 로컬 FastAPI의 직접 호출 UI는 유지한다.
## What
공개 사이트의 현재 소스를 팀 검토 대상으로 복원한다. 비밀값·사용자 자료·런타임 상태는 포함하지 않는다.
## How
frontend/account/public/demo/assets에 hosted 전용 덮어쓰기 자산으로 둔다. 관리자 서버 route PR과 함께 패키징한다. backend/ui의 직접 호출 JS를 바꾸지 않는다.
## AC
Given 복원 파일 When 공개 원본과 비교 Then 의도한 경로 조정 외 내용이 일치한다.
Given 전체 연관 PR 적용 When 의존 파일 검사 Then 로컬 상대 경로가 존재한다.
Given 미인증 또는 권한 부족 When 보호 경로 요청 Then 접근을 거절한다.
