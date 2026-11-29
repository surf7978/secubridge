# 테스트·평가 해시의 플랫폼 일관성

## Why
Windows의 CRLF 체크아웃에서 평가셋 내용은 바뀌지 않았는데 원시 바이트 해시가 달라 테스트와 평가가 실패할 수 있다. 현재 홈 화면 테스트도 화면에 없는 과거 문구를 요구한다. main 병합 뒤에도 같은 전체 테스트를 실행해 회귀를 빠르게 확인해야 한다.

## Goal
- 동결 평가셋의 해시 확인 결과가 Windows와 Linux에서 같다.
- 평가셋의 내용과 `evals/FROZEN.json`에 기록한 해시는 바꾸지 않는다.
- 공개 진입점 테스트가 현재 화면 계약을 검사한다.
- 전체 테스트, 검색 회귀 게이트, PostgreSQL 재시작 재개 시험이 PR과 main push에서 실행된다.
- PostgreSQL 시험은 격리된 임시 DB와 합성 fixture만 사용한다.
- Out of Scope: 운영 PostgreSQL, OpenRouter, Deep Agent를 사용하는 통합 환경 구축.

## What
- 동결 평가셋을 검증하거나 JSONL 입력의 재현 지문을 기록하는 테스트와 평가 스크립트가 공통 정규화 함수를 사용한다.
- 홈 화면 테스트는 실제 인증·상태 안내와 상태 확인 링크를 검증한다.
- CI는 PR과 main push마다 전체 pytest 및 동결 v2 평가 표본의 BM25 회귀 게이트를 실행한다.
- 별도 job은 `pgvector/pgvector:pg16` 서비스와 `g4_test_ci` DB를 만들고 실제 프로세스 재시작 후 승인 재개 시험을 실행한다.

## How
- `backend.services.artifact_identity.sha256_utf8_lf`로 텍스트 파일의 CRLF/CR 줄바꿈을 LF로 정규화한 뒤 해시한다.
- 동결 평가셋을 읽거나 짝비교 입력 지문을 계산하는 모든 경로가 같은 함수를 사용한다.
- `.github/workflows/ci.yml`에 `main` push 실행을 추가한다.
- CI 평가 게이트는 동결 v2의 고정 8문항으로 BM25 `Recall@5`·`MRR`을 계산하고 기준 대비 0.02 이상 하락하면 실패한다.
- Postgres job은 `G4_TEST_DATABASE_URL`에 전용 `g4_test_*` DB만 허용하는 기존 재시작 시험을 실행한다. 사용자 DB나 provider API는 호출하지 않는다.
- `evals/dataset_v1.jsonl`과 `evals/FROZEN.json`은 수정하지 않는다.

## AC
| Given | When | Then |
|---|---|---|
| 같은 텍스트 파일의 LF·CRLF·CR 버전 | 공통 해시 함수로 해시 | 모두 같은 SHA-256 반환 |
| Windows 또는 Linux 체크아웃 | 동결 평가셋 확인 | 기록된 SHA-256과 일치 |
| 현재 공개 진입점 | 테스트 실행 | 현재 안내 문구와 확인 링크가 통과 |
| PR 또는 main push | CI 실행 | 검색 회귀 게이트와 `python -m pytest -q` 통과 |
| PR 또는 main push | Postgres 서비스 job 실행 | 시험이 skip 없이 프로세스 재시작 후 승인 재개를 통과 |
