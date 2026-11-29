# G4-03 승인 interrupt와 PostgreSQL 재개 검증 — 2026-11-02

## 판정

**G4-03 재개 경로 통과.** 승인 대기 상태를 PostgreSQL에 저장한 뒤, 첫 실행 프로세스가 끝난 다음 별도 Python 프로세스에서 같은 실행을 승인해 완료했다.

## 실행 조건

- 기준 코드: `origin/main@0e02417`, 작업 브랜치 `test/g4-approval-resume`
- 런타임: Python 3.12.16, PostgreSQL 16
- 저장소: 임시 PostgreSQL 컨테이너의 전용 `g4_test_approval_resume` 데이터베이스. 운영 DB와 프로젝트 Compose 볼륨은 사용하지 않았다.
- 두 프로세스 모두 FastAPI lifespan과 실제 `create_workflow_runtime()`을 실행했다. 따라서 PostgreSQL 연결 풀, `PostgresSaver`, 승인 이력 테이블, 승인 API 및 PostgreSQL advisory lock 경로를 사용했다.
- 외부 모델 대신 결정적 테스트 어댑터를 주입했다. 모델 설정은 runtime 초기화 조건만 만족시키며 실제 공급자 호출은 없었다.

## 확인 결과

1. 첫 프로세스에서 `POST /v1/remediation/answer`가 HTTP 200 `pending_approval`을 반환했다. PostgreSQL checkpoint에 interrupt와 동일한 `draft_id`가 저장되었고 검색·근거판정·초안작성·검증 어댑터는 각각 1회 호출됐다.
2. 첫 프로세스 종료 후 두 번째 프로세스가 새 runtime과 checkpointer를 열었다. 같은 프로젝트·실행 ID로 interrupt, 초안 ID, 시작 사용자 범위를 복구했고 `retrieval_hash`도 재개 전후 같았다.
3. 두 번째 프로세스의 승인 API가 HTTP 200 `approved`를 반환했다. 최종 checkpoint 상태도 `approved`였고, 재개 시 검색·근거판정·초안작성·검증은 다시 호출되지 않았다.
4. 같은 승인 재요청은 HTTP 200 `approved`로 멱등 처리됐다. 반대 결정은 HTTP 409 `DECISION_ALREADY_RECORDED`로 거부됐다. 승인 이력은 초안 ID당 1건이며 시작 사용자, 검토자, 프로젝트 ID가 기대한 값과 일치했다.

## 재현

Python 3.12 환경에 `backend/requirements-dev.txt`를 설치하고, 별도 PostgreSQL 16 데이터베이스를 `g4_test_` 접두사 이름으로 준비한다. 예를 들어 PowerShell에서 다음처럼 실행한다.

```powershell
docker run --rm --name proj3-g4-test-db -p 127.0.0.1:55432:5432 `
  -e POSTGRES_USER=postgres -e POSTGRES_PASSWORD=g4-test-only `
  -e POSTGRES_DB=g4_test_approval_resume postgres:16
```

다른 터미널에서 저장소 루트 기준:

```powershell
$env:G4_TEST_DATABASE_URL = "postgresql://postgres:g4-test-only@127.0.0.1:55432/g4_test_approval_resume"
python -m pytest -q tests/test_postgres_approval_resume.py
```

검증 스크립트는 동일한 테스트 DB를 쓰는 별도 Python 프로세스 두 개를 순서대로 실행한다. 임시 DB를 제외한 평가 자료와 평가셋은 변경하지 않는다.

## 범위와 남은 확인

- 확인한 범위: PostgreSQL checkpoint 복구, FastAPI 승인 API, approval history, 재요청 및 반대 결정 결과.
- 통합 테스트와 승인 관련 회귀 테스트 35건 통과.
- 전체 테스트 모음은 이번 작업에서 끝까지 실행하지 않았다. 공식 v1 검색 기준선 재측정도 사용자 지시에 따라 실행하지 않았으며, 동결 평가 파일과 기존 결과는 변경하지 않았다.
- G4 전체 게이트는 미완료다. 장기기억, 두 평가 계정의 격리, Supervisor와 전문 에이전트의 시연·비교 근거는 별도 작업으로 남는다.
