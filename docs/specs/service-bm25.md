# 공식 청크와 서비스 BM25 검색 연결
## Why
공식 청크와 평가용 BM25는 있지만 backend/rag/retrieve.py가 미구현이다.
평가 코드와 서비스가 같은 계산을 사용하고 공식 인용 정보를 보존해야 한다.
## Goal
- 공식 chunks.jsonl을 읽고 기존 BM25로 검색한 원본 레코드에 score와 retrieval_method만 추가한다.
- 기존 평가 코드의 BM25·ngram·load_chunks 이름과 계산을 유지한다. 새 의존성은 추가하지 않는다.
- Out of Scope: 평가 초안·정답·청킹 변경, 메타데이터 필터·밀집 검색·RRF·리랭킹 개선, 모델·그래프·로그인·업무 API·실제 배포.
## What
내부 retrieve 호출 → 공식 청크 중 duplicate_of가 null인 레코드 → 공유 BM25 → 상위 k개 원본 정보 반환.
잘못된 질의·k, 없는 코퍼스, 중복 ID·필수 필드 누락·빈 코퍼스는 명시적으로 거절한다.
## How
- backend/rag/bm25.py로 기존 ngram·BM25를 이동하고 평가 모듈에서 같은 이름으로 가져온다.
- backend/rag/retrieve.py는 기존 dict 반환 계약을 유지한다. backend.contracts.Chunk로 강제 변환하지 않는다.
- chunk_id·doc_id·source_path·page·page_spans·chunk_sha256·OCR 정보 등 공식 필드는 그대로 보존한다.
- 파일 경로·수정 시각·크기를 키로 인덱스를 캐시한다. 반환값은 복사해 캐시 오염을 막는다.
- 컨테이너/배포 허용 목록에 공식 data/chunks.jsonl 하나만 추가한다. 원문·평가 데이터·업로드는 계속 제외한다.
- 검색 점수는 답변 정확성이나 근거 충분성 판정이 아니다. 업무 API는 이 PR에서 공개하지 않는다.
## AC
| Given | When | Then |
|---|---|---|
| 평가·서비스 모듈 | BM25·ngram 사용 | 같은 구현을 참조 |
| 공식 형식과 복제 표시가 있는 합성 청크 | 검색 | 복제 제외, 상위 k와 원본 정보 유지 |
| 반환값의 중첩 페이지 정보를 변경 | 같은 질의 재검색 | 캐시 원본 유지 |
| 파일 갱신 또는 입력 오류 | 재검색 | 인덱스 갱신 또는 명시적 오류 |
| 배포 목록 | 파일 허용 여부 확인 | 공식 청크만 추가 허용, 원문·정답 제외 |
