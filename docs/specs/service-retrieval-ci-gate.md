# 서비스 기본 검색 경로 CI 게이트

## Why

- **페르소나**: 배포 전 검색 경로를 확인하는 개발자와 검토자
- **상황**: 현재 CI 점수 게이트는 동결 v2의 BM25 8문항만 실행한다.
- **문제**: 그래프의 기본 검색 경로가 하이브리드·리랭킹에서 빠져도 이 게이트는 감지하지 못한다.
- **측정 지표**: 기본 그래프 경로와 재정렬 실패 축소 경로의 CI 계약 검사 통과율 100%.

## Goal

- **성공 기준**: PR CI에서 그래프 기본 검색이 `hybrid_retrieve()`를 통해 1단계 `cohere/rerank-4-pro`와 2단계 `cohere/rerank-5-fast`(상위 5개 순서만 재정렬)에 도달하고 `hybrid_rerank`를 기록하는지 검사한다. 1단계 실패 시 `hybrid_rrf`·`rerank_failed`, 2단계만 실패 시 1단계 순서·`reorder_failed`를 기록하는지도 검사한다.
- **Out of Scope**: 모델·검색 조합 변경, Recall@5·MRR 점수 목표 변경, 실제 공급자 호출, 운영 인증 질의, 기존 BM25 게이트 변경.

## What

- **Happy Path**: 그래프가 기본 검색기를 호출하고, 검색기가 BM25와 dense 후보를 합친 뒤 재정렬 결과를 상위 5개와 메타데이터에 반영한다.
- **Edge Case**: 재정렬 공급자가 실패하면 RRF 순서를 사용하고 그래프 상태에 축소 사유를 남긴다. 모델 호출은 고정 응답으로 대체하며 네트워크 요청이 없어야 한다.

## How

- `tests/test_service_retrieval_ci_gate.py`에서 실제 그래프와 `hybrid_retrieve()`를 함께 실행한다. 코퍼스 BM25는 로컬 색인을 쓰고 dense 순위·재정렬 응답만 고정한다.
- `.github/workflows/ci.yml`의 `test` job에서 기존 BM25 게이트 뒤에 위 검사를 독립 단계로 실행한다.
- 성공·실패 모두 검색 결과의 `retrieval_method`, `retrieval_degraded`, `rerank_calls`, 재정렬 모델과 문서 입력을 검사한다.

## AC

- **Given** 정상 재정렬 응답 **When** 기본 그래프 검색을 실행하면 **Then** `rerank-4-pro` 1회, 상위 5개로 `rerank-5-fast` 1회를 호출하고(`rerank_calls=2`) 2단계 1위가 결과 1위이며, 결과 5개의 `retrieval_method`가 `hybrid_rerank`, 축소 사유가 없음으로 기록된다.
- **Given** 1단계 재정렬 오류 **When** 기본 그래프 검색을 실행하면 **Then** 2단계를 호출하지 않고 결과의 `retrieval_method`가 `hybrid_rrf`, 그래프의 `retrieval_degraded`가 `rerank_failed`다.
- **Given** 2단계 재정렬 오류 **When** 기본 그래프 검색을 실행하면 **Then** 1단계 순서를 그대로 쓰고 `retrieval_method`가 `hybrid_rerank`, `retrieval_degraded`가 `reorder_failed`다.
- **Given** CI 구성 **When** PR `test` job이 실행되면 **Then** BM25 점수 게이트와 별도 서비스 경로 검사가 모두 실행된다.
