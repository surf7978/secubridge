# Langfuse score·identity smoke — 2026-11-09

## 범위

저장소 고정 Langfuse SDK 5.0.4로 trace attribute와 evaluation score가 실제 프로젝트에 수신되는지 synthetic 한 문항으로 확인했다. 전체 v2 검색 평가나 공식 점수 비교는 실행하지 않았다.

## 결과

| 항목 | 결과 |
|---|---|
| Trace ID | `255c856170c1272d9949137db093a03b` |
| Langfuse trace | [Q001 synthetic BM25 smoke](https://langfuse.34.158.201.185.sslip.io/project/proj3-d-security/traces/255c856170c1272d9949137db093a03b) |
| Root / child | `proj3.eval.query` → `proj3.rag.retrieve.bm25` |
| 원문 ID 필드 | `user_id=g6-smoke-user`, `session_id=g6-smoke-session-97508bce9571` |
| 등록한 score | `bm25_recall_at_5=0.00` (`dataset_v2.jsonl` Q001의 실제 BM25 결과) |
| 전송 확인 | SDK `flush()` 성공; Langfuse UI에서 trace·root/child·session·user·score 확인 |
| 관측 시간 | Langfuse가 root·child Duration을 표시함. 단일 즉시 종료 smoke라 단계 지연 분석에는 사용하지 않음 |

Trace에는 질문 본문을 보내지 않고 query ID, 검색 청크 참조·점수, dataset hash, synthetic 사용자·세션 ID만 기록했다. `Q001` 점수는 실제 계산값이지만 검증용 단일 smoke이며, 공식 평가 결과로 해석하지 않는다.

## 실제 workflow 단계 지연 예시

[프로젝트의 workflow trace](https://langfuse.34.158.201.185.sslip.io/project/proj3-d-security/traces/1adb6b4c1ce448dc8a7c8a8d6637e50e)에서 root 30.02초, supervisor 2.74초, 검색 2.84초, evidence grading 4.46초를 확인했다. 이는 단일 기존 실행 예시라 전체 latency 분포는 아니며, LLM generation 및 multi-agent 단계의 상세 Duration도 trace tree에서 확인할 수 있다.

## 동결 v2 전체 연결 실행 — 2026-11-11

`main` `7c94a30`의 깨끗한 작업 트리에서 `DEMO_MODE=0 python evals/run_baseline.py dataset_v2.jsonl`을 실행했다. 검색은 로컬 BM25·KURE dense·RRF만 사용했고 생성 모델 호출은 없다. [원시 결과](../evals/results/baseline_dataset_v2.json)에 실행 ID와 문항별 `langfuse_trace_id`를 남겼다.

| 항목 | 값 |
|---|---|
| run_id | `17abaa2eb41e49a7bea6058724348a27` |
| 측정 시각 | 2026-11-11 21:57 KST |
| 평가셋 | `dataset_v2.jsonl` 동결, sha256 `d7f889cc…4b34ede` |
| 코퍼스 | manifest `5b9c2ea91d97` 일치, 고유 청크 13,234 |
| provenance | `git_dirty=false`, `is_official_evaluation=true` |
| Langfuse | trace 50건(관련 25·비관련 25), score 300개(관련 25 × 방식 3 × 지표 4), `flush` 성공 |

| 방식 (관련 25건) | Recall@5 | Recall@10 | MRR | nDCG@10 |
|---|---:|---:|---:|---:|
| BM25 | 0.388 | 0.421 | 0.332 | 0.325 |
| dense (KURE-v1) | 0.521 | 0.615 | 0.384 | 0.418 |
| RRF | 0.413 | 0.643 | 0.359 | 0.411 |

Langfuse UI에서 첫 문항 trace([`f24525bf…`](https://langfuse.34.158.201.185.sslip.io/project/proj3-d-security/traces/f24525bf0dcfaaecdc2c90f45d7d5f3d))의 `proj3.eval.query` → BM25·dense·RRF 자식 span과 연결된 score 12개, Scores 화면의 같은 시각 score 기록을 확인했다. score 300개 전체를 UI에서 하나씩 세지는 않았고 개수는 SDK 등록 수(`langfuse_score_count`)다. BM25 Recall@5 0.388은 EVAL_REPORT 5장의 서비스 BM25 v2 측정값과 같다.

## 대시보드 스크린샷 — 2026-11-11

계정 정보가 보이는 왼쪽 메뉴는 잘라 냈다.

1. 동결 v2 평가 trace 상세: `proj3.eval.query` 아래 BM25 0.03초·dense 1.17초·RRF span과 이 trace에 연결된 score 12개.

   ![v2 평가 trace와 연결 score](images/g6/01_eval_trace_scores.png)

2. Scores 목록: 같은 실행(21:57 KST)의 score가 trace ID와 함께 기록됨. 최근 1일 필터에서 50행 기준 6쪽.

   ![Scores 목록](images/g6/02_scores_list.png)

3. 실제 workflow trace(`1adb6b4c…`, 11/09) Timeline: 단계별 Duration·비용.

   ![workflow 단계별 지연](images/g6/03_workflow_timeline.png)

## 느림의 원인 — 단일 trace 판독

3번 trace의 전체 30.02초 중 LLM generation이 붙은 단계(supervisor 1.65·근거 판정 4.45+4.23·rewrite 1.25·G4 표준 2.00·조치 2.29·fix plan 4.18·검증 2.15·수정 3.54초)가 합계 약 25.7초(약 86%)였다. 검색은 첫 호출 2.84초, 재검색 22ms로 합계 약 2.9초다. 가장 큰 단계는 두 번의 근거 판정(evidence grading) 8.7초였다. 따라서 이 실행의 지연은 검색이 아니라 순차 LLM 호출 수에서 나온다. 단일 실행 판독이라 지연 분포나 일반적 원인으로 확정하지 않으며, 첫 검색 2.84초가 색인 초기 적재 때문인지는 확인하지 않았다.
