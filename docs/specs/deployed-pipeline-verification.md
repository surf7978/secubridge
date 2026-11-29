# 배포 파이프라인 자동 확인

## Why
- 화면에는 실행이 있지만 구형 `GET /api/public/traces/{id}` 조회가 404여서 미확인으로 기록됐다.
- 같은 트레이스를 v2 observations API로 조회하면 200이다. 서버·모델 변경이 필요한 문제가 아니다.

## Goal
- 기존 트레이스를 모델 재호출 0회로 확인하고, 질문 1건 실행에도 같은 확인 함수를 사용한다.
- 정확도 평가·승인 재개·배포·서버 설정 변경은 범위 밖이다.

## What
- `python scripts/verify_deployed_pipeline.py --recheck-trace <trace_id>`: 원장의 해당 실행만 재조회한다.
- `--execute`: 동결 코어 1번 질문을 배포 API에 한 번만 전송한다. 여러 내부 모델 호출·비용이 발생할 수 있다.
- 옵션 없이 실행하면 배포 준비 상태만 조회한다. `.env`는 프로젝트 루트에서 읽는다.
- `--history`로 원장 경로를 지정하며 기본값은 `output/run_history.jsonl`이다.

## How
- v2 API의 traceId·시간 범위·cursor를 사용한다. 조회는 최대 3회, 회당 최대 5페이지다.
- 수신 확인과 호출 기록 완전성을 구분한다. 예상 모델 호출 수와 루트 관측값까지 확인한다.
- HTTP 상태·오류 유형·모델별 실제 사용량·비용을 저장한다. 없는 비용은 0으로 만들지 않는다.
- 기존 원장은 고치지 않고 verification_update를 추가한다. DB 확인은 원래 실행의 증거를 재사용한다.
- API 응답 본문·metadata·인증키는 진단 출력에 남기지 않는다. Git에는 원장·.env를 포함하지 않는다.

## AC
- Given 구형 조회 404, When v2에 같은 트레이스가 있음, Then 200과 호출 수를 기록한다.
- Given 지연·401·403·404·연결 오류·일부 호출만 수신, Then 각각 구별하며 성공으로 처리하지 않는다.
- Given 재조회, Then 질문 요청 없이 기존 행 보존·새 검증 행 추가. 모의 HTTP 테스트와 기존 트레이스로 검증한다.
- 2026-11-03 검증: 모의 테스트 16개 통과. 동일 트레이스 구형 조회 404, v2 조회 200.
- 기존 실행에서 관측값 17개·모델 호출 5개·10,783토큰·비용 $0.0017412 확인. 신규 모델 호출 0회.
- 참고: https://langfuse.com/self-hosting/upgrade/upgrade-guides/upgrade-v3-to-v4
- 참고: https://langfuse.com/docs/api-and-data-platform/features/public-api
