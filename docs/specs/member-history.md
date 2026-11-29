# 회원별 활동 이력 조회

## Why
활동 단위 목록은 같은 회원이 반복되고 상세정보를 찾기 위해 스크롤해야 한다.
## Goal
최근 180일 회원별 전체 건수를 회원·건수·상세정보 3열로 표시한다.
상세정보는 누른 행 아래 표시하고 닫기는 스크롤과 무관하게 유지한다.
## What
회원별 최근 활동순 목록을 페이지로 조회한다. 상세정보는 아이디·닉네임·이메일과 날짜별 활동을 보여준다.
최근 6건부터 더 보기로 확장하고 전체·화면 이동·계정 활동 필터를 제공한다.
## How
기존 관리자 세션 검사와 /api/password/admin 경로를 재사용한다.
GET /activity/members는 max(activity.id) 커서로 회원을 페이지 처리하며 count는 최근 180일 전체다.
GET /members/{username}/activity는 id 커서와 kind(all/view/account)로 페이지 처리한다.
시각은 실제 DB timestamptz를 ISO로 전송하고 브라우저에서 Asia/Seoul 날짜·시각으로 묶는다.
원문·비밀번호는 반환하지 않는다. 새 스키마와 배포 설정 변경은 없다.
## AC
- Given 같은 회원의 50건 이상 기록, When 목록, Then 한 행과 전체 건수.
- Given 다른 날짜의 기록, When 상세정보, Then 한국 시간 날짜별 최신순 표시.
- Given 비관리자, When 두 API, Then 401 또는 403.
- Given 상세정보, When 스크롤, Then 닫기가 계속 보이고 Escape로 닫힌다.
- Given 필터와 더 보기, When 선택, Then 해당 회원·종류의 기록만 표시한다.
