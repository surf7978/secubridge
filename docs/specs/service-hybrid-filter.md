# 서비스 검색을 하이브리드(BM25+dense RRF)와 문서군 필터로 교체
## Why
- 페르소나·상황: 보안약점 진단 지적사항을 받은 공공 SI 개발자·보안 담당자가 조치 근거(가이드·고시 조문·쪽)를 찾는다.
- 문제: 서비스 `backend/rag/retrieve.py`는 BM25만 쓴다. v1에서 BM25 Recall@10은 0.500이고, 평가에서 채택한 RRF+문서군 필터는 0.800이다(`EVAL_REPORT.md` 3장 #0·#2). D4 단일 에이전트가 평가와 다른 검색을 쓰면 점수가 서비스 품질을 대표하지 못한다.
- 측정 지표: v1 관련 15건 Recall@10·MRR(`chunk_id` 정확 일치), 검색 1회 지연.
## Goal
- 서비스 retrieve를 평가 실험 #2와 같은 계산으로 바꾼다: 문서군 필터 → BM25·dense 각 상위 10 → RRF(K=60) → 상위 k.
- 성공 기준(제안값, 조원 합의 필요): 서비스 retrieve로 v1을 재측정한 Recall@10이 `evals/results/filter_dataset_v1.json`과 같다(0.800, 문항별 순위 동일). 모델 적재 후 검색 1회 p50 1초 이하(로컬 MPS·CPU 각각 실측해 기록).
- Out of Scope: 리랭킹(실험 #1 DISCARD), 평가셋·정답·청킹·임베딩 모델 변경, 필터 규칙 추가·수정(바꾸면 사전 등록 후 재측정), 거절 임계값, 그래프·업무 API·배포.
## What
Happy Path: retrieve(question, k) → `route(question)`으로 문서군 결정 → 허용 문서군의 BM25·dense 결과 각 상위 max(10, k) → RRF → 상위 k개 원본 레코드 반환.

| # | 상황 | 처리 방식 |
|---|---|---|
| EC-01 | 어떤 규칙에도 안 걸린 질문 | 필터 없이 전체 고유 청크에서 검색 (`filter_groups: []`) |
| EC-02 | 필터 후 허용 청크가 k개 미만 | 있는 만큼만 반환. 빈 결과면 필터 없이 다시 검색하고 `filter_fallback: true` 표시 |
| EC-03 | `source_path`가 NFD(macOS) | 문서군 판정 전에 NFC로 정규화 (실험 #2 버그 재발 방지, 고유 청크 6,907개가 NFD) |
| EC-04 | pgvector 테이블이 없거나 비었음, 또는 적재된 `chunk_id`·`chunk_sha256` 집합이 현재 고유 청크와 다름 | `ComponentNotConfigured("EMBEDDING")`로 명시적 실패. BM25 단독으로 조용히 떨어지지 않는다 |
| EC-05 | 빈 질문, k가 양의 정수가 아님 | 기존 `QUESTION_REQUIRED`, `POSITIVE_K_REQUIRED` 유지 |
| EC-06 | chunks.jsonl 갱신 | BM25는 기존처럼 경로·수정 시각·크기 키로 다시 색인하고, pgvector와 해시가 어긋나면 EC-04 |
| EC-07 | DB 연결 실패(`DATABASE_URL` 없음, 접속 거부) | `ComponentNotConfigured("VECTOR_DB")`로 명시적 실패 |
## How
- `evals/doc_filter.py`(GROUPS, RULES, route, allowed)를 `backend/rag/doc_filter.py`로 옮기고 평가 모듈은 같은 이름으로 가져온다(BM25를 옮긴 `service-bm25.md`와 같은 방식). 규칙 내용은 바꾸지 않는다.
- 벡터DB는 가이드 4-2 권고대로 pgvector를 쓴다(compose `db` = `pgvector/pgvector:pg16`, 운영은 Supabase pgvector). BM25는 가이드 권고대로 애플리케이션에서 계산하고 RRF로 합친다.
- 테이블 `chunk_embeddings(chunk_id text primary key, doc_id text, source_path text, doc_groups text[], chunk_sha256 text, embedding vector(1024))`. `source_path`는 NFC로 저장하고, `doc_groups`는 적재 시 `GROUPS`로 미리 계산한다(mobile처럼 한 문서가 여러 문서군에 속할 수 있어 배열).
- 임베딩은 오프라인에서 만든다: `nlpai-lab/KURE-v1`, `normalize_embeddings=True`(기존 `python evals/retrievers.py embed` 결과 13,234×1024를 적재). 서비스는 질의 한 개만 임베딩한다. 장치는 환경 변수로 고르고 기본은 CPU.
- dense 질의: `SELECT chunk_id FROM chunk_embeddings WHERE (cardinality($groups) = 0 OR doc_groups && $groups) ORDER BY embedding <=> $q LIMIT $n`. ANN 인덱스(HNSW·IVFFlat)는 만들지 않고 정확 검색한다. 13,234행이면 전수 비교로 충분하고(1주 10강), ANN과 WHERE 필터를 같이 쓰면 결과가 n개보다 적게 나올 수 있어 평가와의 동일성이 깨진다.
- 평가 스크립트(`evals/retrievers.py`)는 지금처럼 numpy 캐시로 잰다. 서비스 pgvector 결과가 numpy 결과와 같은지를 AC로 확인한다.
- RRF는 `evals/retrievers.py`의 `rrf`(K=60)를 backend로 옮겨 평가와 공유한다.
- 반환 dict 계약 유지: 원본 필드 그대로 + `score`(RRF 점수), `retrieval_method: "hybrid_rrf"`, `filter_groups`(정렬된 목록), `filter_fallback`(bool), `ranks`(`{"bm25": int|null, "dense": int|null}`).
- 임베딩은 로컬 모델이라 질문·코퍼스가 외부로 나가지 않는다. LLM 호출 없음.
- **구현 전 합의(미결정)**:
  1. `sentence-transformers`(torch 포함) 의존성 추가 여부와 이미지 크기 영향. 대안은 질의 임베딩만 하는 경량 런타임.
  2. 데모 모드 스냅샷(`db/02_schema.sql`, `db/03_snapshot.sql` 식) 형식과 크기. 벡터만 float32로 54MB이고, SQL 텍스트로 쓰면 그보다 커진다(크기 미측정). 가이드는 스냅샷이 수십 MB가 될 수 있으니 저장소 한도를 확인하라고 한다. 후보: 바이너리 COPY 파일, `halfvec`(절반 크기, 정밀도 손실이라 평가 동일성 재확인 필요), 저장소 밖 배포.
  3. KURE-v1 모델 파일(`model.safetensors` 2.27GB)을 컨테이너에서 어떻게 받을지(빌드 시 다운로드 또는 볼륨). 가이드는 미리 받아 `HF_HUB_OFFLINE=1`로 실행되는지 확인하라고 한다.
## AC
| Given | When | Then |
|---|---|---|
| 평가·서비스 모듈 | 필터·RRF 사용 | 같은 구현을 참조 (`backend/rag`) |
| 합성 청크(문서군 2개)와 고정 가짜 임베더 | "개인정보" 질문 검색 | privacy·law 문서군 청크만 반환, `filter_groups == ["law", "privacy"]` |
| 규칙에 안 걸리는 합성 질문 | 검색 | 전체에서 검색, `filter_groups == []` |
| NFD 경로의 "모바일" 문서 | "모바일 앱" 질문 검색 | mobile 문서군으로 인정되어 반환됨 |
| 허용 청크 0개가 되는 필터 | 검색 | 필터 없이 결과 반환, `filter_fallback == true` |
| 적재된 `chunk_sha256` 하나가 현재 청크와 다름 | 검색 | `ComponentNotConfigured("EMBEDDING")` |
| `DATABASE_URL` 없음 | 검색 | `ComponentNotConfigured("VECTOR_DB")` |
| 실제 임베딩을 적재한 compose `db`, 동결 v1 30건 | 필터 적용 dense 상위 10 조회 | numpy 전수 비교(`evals/retrievers.py`)와 문항별 `chunk_id` 순서가 같음 |
| 실제 코퍼스·임베딩, 동결 v1 | 서비스 retrieve로 재측정 | Recall@10 0.800, 문항별 상위 10이 `filter_dataset_v1.json`과 같음 |
