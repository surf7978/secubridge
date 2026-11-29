# 답변 API의 근거 문서 표시 보강

## Why
문서 ID만으로는 사용자가 근거를 찾기 어렵고 PDF 쪽 범위·판본·출처 누락을 구분하기 어렵다.
## Goal
기존 답변·승인 API와 기존 필드를 유지하며 문서명·출처 URL·시작/끝 쪽을 선택 필드로 추가한다.
Out of Scope: 모델·프롬프트·검색 순위·인증·데모 변경, 새 API, 코퍼스·동결 질문 변경, 배포.
## What
- 공식 청크의 page_start/page_end와 manifest의 source_url·title·edition을 전달한다.
- title이 없으면 source_path의 파일명을 NFC로 표시한다. 파일명에 있는 연도를 판본으로 추정하지 않는다.
- 출처·판본·쪽 범위가 없으면 null을 유지한다. 기존 checkpoint의 새 필드 누락도 허용한다.
## How
- Chunk와 CitationResponse가 선택적 CitationMetadata를 공유한다.
- 신규 page_start/page_end는 원본 PDF의 1부터 시작하는 쪽 번호다. 정수만 허용하고 끝 쪽은 시작 쪽 이상이어야 한다.
- 기존 page_index/page_label은 해석을 바꾸거나 자동으로 1을 더하지 않는다.
- 검색 결과 정규화에서 공식 메타데이터를 붙이고, 기존 API 응답에 같은 값을 전달한다.
- 두 검색 snapshot hash에 존재하는 신규 메타데이터를 포함한다. 값이 전부 null인 기존 자료의 hash는 유지한다.
- LLM의 근거 payload와 검색 순위는 변경하지 않는다. 새 필드는 표시·출처 확인용이다.
## AC
- PDF 쪽 범위 181–182와 URL이 정규화→모의 HTTP 답변의 인용에 그대로 나타난다.
- 파일명에 2021이 있어도 edition이 없으면 document_version은 null이다.
- 기존 필드와 기존 checkpoint를 읽을 수 있고, 신규 값이 없을 때 기존 hash가 동일하다.
- 문서명·URL·쪽 범위가 바뀌면 snapshot hash가 바뀐다. 잘못된 쪽 번호와 역전된 범위는 거부한다.
