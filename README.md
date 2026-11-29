# SecuBridge · 공공 SI 개발보안 조치 지원

개발보안 진단 지적사항에 대해 근거 문서를 찾고, 인용이 연결된 조치안을 작성해 검토자까지 이어 주는 AI 휴먼 7기 팀 프로젝트입니다.

[공개 포트폴리오와 평가](https://surf7978--secubridge.us-east.modal.run/portfolio) · [워크플로우 체험](https://surf7978--secubridge.us-east.modal.run/demo)

## 팀 프로젝트 소스

[FastAPI와 LangGraph](backend), [업무·계정 프런트엔드](frontend), [DB 마이그레이션](supabase/migrations), [문서 전처리](data/build_chunks.py), [평가 도구](evals), [테스트](tests), [배포 스크립트](scripts)를 포함합니다. 팀의 CI 설정은 `ci-templates/`에서 확인할 수 있습니다. [팀 프로젝트 이력](docs/TEAM_PROJECT_HISTORY.md)

## 담당 업무

윤태현은 FastAPI와 LangGraph를 연결해 조치안의 인용문을 원문과 대조하고, 검토자의 승인·반려 후 같은 실행을 재개하는 업무 흐름을 구현했습니다. 팀의 고정 검색 평가 50문항에서 실행 기록과 평가 점수 300개를 Langfuse에 연결했습니다.

## 구성과 실행

- `frontend/ui/`에 소개·시연·업무 화면이 있습니다. `backend/`에 FastAPI, 검색, 그래프, 인용 검증과 승인 코드가 있습니다.
- `scripts/modal_secubridge.py`는 공개 웹과 작업 워커를, `scripts/modal_secubridge_model.py`는 인증된 모델 앱을 정의합니다.
- `docker compose up -d --build`로 로컬 API와 PostgreSQL을 시작하고 `http://localhost:8000/health`를 확인할 수 있습니다. 검색·기록 재생·운영 배포에 필요한 자료는 [데이터 준비 안내](data/README.md)를 참고하세요.
- Python 3.12로 `backend/requirements-dev.txt`를 설치한 뒤 `python -m pytest tests/test_citation_metadata.py tests/test_workflow_bridge.py`를 실행합니다. PostgreSQL 승인 재개 통합 테스트에는 별도 테스트 DB 설정이 필요합니다.

GitHub에는 실행 소스와 시연 자산을 제공합니다. 현재 서비스의 검색 코퍼스와 모델 가중치, 배포 환경의 비밀값은 별도로 관리합니다.
