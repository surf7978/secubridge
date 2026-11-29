# 배포·운영 후속 검증 상태 — 2026-11-13

## 기존 작업과 중복 여부

GitHub PR 전체 385건의 제목·본문·상태와 로컬 worktree 44개의 목록·미커밋 변경을 조사했다. 운영 관련 PR의 파일 목록, 현재 main 코드, 관련 로컬 산출물을 대조했다. 모든 PR의 코드를 전수 검증했다는 의미는 아니다. 기준 main은 `92648ac`이다. 아래 PR 상태와 트래픽은 당시 조회 시점의 기록이며 현재 상태를 자동 보장하지 않는다.

| 요구사항 | 기존 산출물 | 이번 확인과 남은 조건 |
|---|---|---|
| 서비스 기본 검색 경로 CI | [PR #378](https://github.com/aihuman-7th/proj3-d/pull/378), 고정 응답으로 hybrid·dense·rerank 연결 검사 | OPEN, main 미반영. 동일 테스트를 다시 만들지 않음 |
| 원격 실행 | [#378 CI 실행](https://github.com/aihuman-7th/proj3-d/actions/runs/43353625408) | 작업이 시작되지 않음. annotation은 계정 결제 실패 또는 사용 한도 증액 필요를 알림. 테스트 실패 원인과 구분 |
| 단계별 검색 지연 | [PR #336](https://github.com/aihuman-7th/proj3-d/pull/336), [LAT-01 원시값](../evals/results/lat01_retrieval_latency_v2.json), [기존 실행기](../evals/measure_retrieval_latency.py) | 50문항 원시값은 이미 main에 있음. 로컬 Mac 측정이므로 운영 측정 대체 불가 |
| 운영 요청 시도 | 로컬 `output/latency-pilot-20261113.jsonl` | 2026-11-13 00:47:46.046659 UTC (= 09:47:46.046659 KST) 시작, 1문항 HTTP 502, 클라이언트 전체 5.75초. trace_id 없음. 이 파일은 Git 추적 대상이 아님 |
| 배포 주소·리비전 | [PR #382](https://github.com/aihuman-7th/proj3-d/pull/382), [배포 안내](../README.md) | gcloud 조회에서 `proj3-d-00058-zhd` 트래픽 100%, 공식 주소 `https://proj3-d-npjhzxlslq-du.a.run.app` 확인 |

PR #378의 검사는 서비스 경로의 연결 계약 검사다. 실제 공급자 가용성·운영 이미지의 벡터·검색 품질 점수를 검증하는 것으로 확대 해석하지 않는다. main의 `.github/workflows/ci.yml`에는 해당 전용 단계가 아직 없다.

## 이번에 회수한 실패 관측의 단계별 원시 시간

[허용 필드만 추출한 원시 기록 8건](../evals/results/operations_audit_20261113/failed_observations.jsonl). Langfuse observations v2 API에서 시작 시각 2026-11-13 00:00~07:00 UTC (= 같은 날 09:00~16:00 KST), limit 100으로 조회해 8건을 받았고 추가 cursor는 없었다. 질문·답변·키·전체 metadata는 저장하지 않았다. 새 모델 요청은 보내지 않았다.

| trace ID | workflow 시작 UTC | workflow 시작 KST | workflow(ms) | supervisor(ms) | chat attempt(ms) | validation event(ms) |
|---|---|---|---:|---:|---:|---:|
| a423cdc17e568db08cbee003995a17f3 | 00:47:48.069 | 09:47:48.069 | 3757 | 3549 | 424 | 0 |
| 564084be66414ebe88cedd22465c3e83 | 01:32:18.905 | 10:32:18.905 | 3879 | 3814 | 372 | 0 |

- 표의 날짜는 모두 2026-11-13이다. JSONL의 `Z` 시각은 UTC 원본이며 KST는 UTC+09:00으로 변환한다. 조회 시간 범위는 측정 시작 시각이나 7시간 전체 관측 완료를 뜻하지 않는다. 실제 조회 실행 시각은 보존하지 못했으므로 추정해 기입하지 않는다.
- 각 값은 서버 관측의 종료 시각 − 시작 시각이다. 부모·자식 span은 중첩하므로 합산하지 않는다. 0ms validation은 이벤트 기록이며 검증 비용이 0이라는 뜻이 아니다.
- 두 trace 모두 `proj3.llm.chat_model.attempt`에 `provider_http_status=404`, `failure_stage=provider_request`, `error_type=OpenAIModelNotFoundError`, `requested_model=openai/gpt-4o-mini`가 기록됐다. workflow와 supervisor도 ERROR다.
- 이 기록의 오류 발생 지점은 채팅 모델 호출이다. URL 설정 오류인지 공급자 모델 제공 조건인지까지는 확인하지 못했다. 임베딩 호출의 404로 단정하지 않는다.
- `environment=server-test`, `provenance_complete=false`이며 운영 리비전·질문 ID와의 검증 가능한 연결이 없다. 첫 trace는 로컬 502 시각과 가깝지만 동일 요청이라는 확정 증거가 아니다.
- 검색·임베딩·리랭커 단계 관측은 이 결과에 없다. 결측값을 0으로 채우거나 정상 운영 문항의 p50/p95로 집계하지 않는다. 두 trace가 서로 다른 질문이라는 것도 확인되지 않았다.

## 완료를 위해 남은 순서

1. 저장소 관리자가 GitHub Actions 결제·사용 한도 상태를 복구한 뒤 **기존 #378**의 원격 검사를 실행한다. 실행 URL·head SHA·게이트 단계 결과를 남긴다.
2. 필수 검사와 팀원 approve 후 PR 작성자가 #378을 병합한다. 병합된 main SHA의 workflow와 실행 결과에서 게이트 포함·성공을 다시 확인한다. 충돌 없음과 CI 통과는 별개다.
3. 배포 담당자가 실제 운영 요청의 trace를 연결하고 채팅 모델 404 원인을 확인한다. 공급자 URL·모델 설정을 확인하되 비밀값은 기록하지 않는다. 이 문서만을 근거로 운영 설정을 변경하지 않는다.
4. 원인 해소 후 문항 ID·task·반복 수·호출/비용 상한·오류 중단 조건을 사전 등록한다. 운영 리비전과 연결되는 요청 1건으로 먼저 확인하고 정상 동작 후 여러 문항을 측정한다. 기존 실행기를 재사용할 수 있는 부분부터 확인한다.
5. 각 문항의 request/trace ID, UTC 시작·종료, 배포 리비전, 상태, 단계별 시간과 결측 이유를 보존한다. 클라이언트 전체 시간과 서버 span 시간을 분리하고 정상·실패 결과를 따로 집계한 문서에 연결한다.

현재 **두 체크포인트 모두 미완료**다. 이번 추가분은 기존 작업 중복 점검과 실패 단계 원시 관측 보존이며, 정상 운영 여러 문항 측정이나 원격 CI 성공을 대신하지 않는다.

## 중복과 공개 범위 재점검

- 기준 main의 `docs/`·`evals/`에서 두 trace ID를 검색했으며 기존 기록은 발견하지 못했다. 열린 PR #377·#378·#381·#383~#386·#388의 변경 파일 목록에는 이번 JSONL 경로가 없다. 이 검사는 모든 외부 저장소나 미공개 기록의 중복 부재를 보장하지 않는다.
- [기존 Langfuse smoke와 workflow 예시](G6_LANGFUSE_SMOKE_20261109.md)는 다른 trace다. LAT-01의 로컬 50문항 원시값은 복사하지 않고 링크만 둔다. 이번 8행은 trace 2개에 딸린 관측이며 **8회 실험이나 2개 정상 문항으로 세지 않는다**. 두 trace가 같은 질문의 재시도인지도 미확인이다.
- 공개 파일의 최상위 필드는 `id`, `traceId`, `parentObservationId`, `name`, `type`, `startTime`, `endTime`, `level`, `environment`, `duration_ms`, `diagnostics`로 제한했다. diagnostics는 오류 종류·공급자 HTTP 상태·실패 단계·요청 모델·결과 상태·출처 완전성 여부만 보존한다.
- trace/observation ID는 관측 연결용 식별자이며 인증 자격증명이 아니다. 시간·단계명·모델명·오류 상태도 공개 파일에 남는다. 사용자·세션·질문 ID, 질문·답변·코드, 이메일, 인증 헤더·키, DB 접속 정보, 원본 오류 본문과 전체 metadata는 포함하지 않는다. 원본 운영 로그 전체를 공개해도 된다는 의미는 아니다.
- 로컬 502 요청과 이번 trace는 연결이 확정되지 않았으므로 각각 별도 기록으로 유지한다. 이 PR을 병합해도 정상 운영 단계별 지연 측정이 완료되거나 서비스의 정확도·저장·실행 완결성이 개선되는 것은 아니다.

## 이후 변경과의 관계

이 기록은 위 시각에 보존된 실패 관측이다. 이후 PR 병합·재배포 뒤에도 같은 오류가 지속된다는 증거가 아니며, 현행 장애로 판단하려면 배포 리비전과 연결된 새 요청을 확인해야 한다.

[PR #388](https://github.com/aihuman-7th/proj3-d/pull/388)은 Voyage-4 벡터의 배포 허용목록과 파일 검증을 보강한다. 이 문서의 채팅 모델 호출 404와는 관측 지점이 다르며, #388의 코드 변경만으로 해당 404가 해결되거나 운영 검색이 정상이라고 결론 내리지 않는다. #388 설명상 실제 GCP 재배포는 수행하지 않았다. 배포 파일 검증과 이번 과거 실패 관측은 중복 실험으로 집계하지 않는다.

#378의 검색 경로 CI, #381의 BM25 청크 비교, #386의 과거 대체재 비교 정정은 각각 검증 대상이 다르다. 이 문서는 그 테스트·평가 결과를 재생산하거나 현재 하이브리드 검색 품질을 판정하지 않는다.
