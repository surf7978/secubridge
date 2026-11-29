# SecuBridge 화면 원본

이 디렉터리가 FastAPI `/demo`, `/login`, `/signup`, `/account`, `/admin`, `/approval` 화면의 원본입니다.

| 폴더 | 역할 |
|---|---|
| `dashboard/` | 대시보드와 그래프, 화면 상호작용 |
| `auth/` | 로그인·회원가입·프로필·관리자 계정 화면 |
| `workflow/` | 조치 작업 공간과 결과서 |
| `approval/` | 담당자 승인 화면 |
| `shared/` | 로고·폰트·테마 등 공통 자산 |
| `landing/` | 이전 소개 시안. 현재 기본 진입 화면에서 사용하지 않음 |

기존 브라우저의 `/demo/assets/<파일명>` URL은 `asset-map.json`을 통해 새 폴더의 파일로 연결됩니다. 폴더를 바꾸거나 파일을 추가하면 이 매핑과 배포 허용 목록을 함께 확인하세요. `frontend/account`는 별도 호스팅 코드이며 이 화면 원본을 스테이징할 때 자산이 복사됩니다.
