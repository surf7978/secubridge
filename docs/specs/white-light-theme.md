# 화이트 라이트 모드

## Why
사용자가 블루 대신 밝은 회색 배경과 흰색 카드의 라이트 모드를 원한다. 기존 차콜 다크는 유지한다.
## Goal
다크 토큰과 대시보드 본문 스타일 변경 0건. 기존 light 저장값 호환. 라이트 일반 텍스트 대비 >=4.5, 동일 레이아웃과 인터랙션 유지. 라이트 스크린샷 1개.
Out of Scope: 레이아웃·기능·인증·API·DB·배포·PR 변경, 로고 원본 변경.
## What
블루를 라이트로 표시. 흰 사이드바·상단바·카드, 회색 배경, 파란 주요 버튼/선택 강조. 배너는 흰색, 큐브 뒤에만 옅은 그라데이션. 라이트 큐브 색상은 파랑→보라, 기존 파형/호버 동작 유지. 상태 의미색은 밝은 배경용으로 조정.
## How
main-presentation.css의 light 토큰과 light 한정 override. theme-color·명칭·캐시 버전 변경. spectralColor의 light 분기만 변경(다크 출력 불변). 로고 PNG의 alpha 확인 후 투명하면 원본 유지, 필요하면 light에만 텍스트 대비 보강. prepare_account_ui로 hosted 사본/staging 갱신, 공개 배포 없음.
## AC
- Given 기존 light 설정 When 새로고침 Then 라이트가 선택되고 흰 카드/회색 배경 표시.
- Given dark When 변경 전후 동일 화면 비교 Then 명칭을 제외한 본문 스타일/그래프 출력 동일.
- Given light When 대시보드/표/모달/워크플로/입력/선택/포커스 표시 Then 대비 >=4.5, 상태 구분 가능, 390px 가로 넘침 없음.
- Given light 큐브 When 마우스 반응 Then 파랑→보라 색상으로 기존 인터랙션 유지.
