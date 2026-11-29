# 조치 작업 공간 UI 모듈 분리

## Why
폼·통신·표시를 담은 단일 파일과 전체 스타일 파일이 커서 변경 검토와 유지보수가 어렵다.
## Goal
기존 화면·업무 동작 변경 없이 통신/폼/표시/초기 연결과 기본/결과서/탭 스타일을 분리한다. 각 PR 변경량 400줄 미만. Out of Scope: 인증·서버 판단·배포·새 기능.
## What
기존 저장·증빙·승인·검사·초안 다운로드, 미저장 입력과 탭 탐색, 공개 읽기 전용 동작을 유지한다.
## How
workflow-client.mjs는 서버 호출과 샘플 읽기만, workflow-forms.mjs는 폼 DOM, workflow-render.mjs는 서버 상태 표시를 담당한다. workflow.mjs는 초기 연결을 담당한다. workflow.css가 기본→결과서→탭 CSS를 같은 순서로 불러온다. DOM helper와 현재 상태는 명시적으로 전달한다.
## AC
- Given 기존 화면 When 분리 모듈로 실행 Then 조치 등록·증빙·승인·검사·다운로드와 승인 후 변경 감지가 유지된다.
- Given 미저장 입력/탭/키보드 When 이동 Then 보존·포커스 동작이 유지된다.
- Given 공개 샘플 When 화면 표시/조작 Then 업무 쓰기는 비활성화되고 실제 업무 API 요청이 없다.
- Given 같은 테마/뷰포트 When 스타일 분리 Then 기존 CSS 규칙·순서가 동일하고 모바일 가로 넘침이 없다.
