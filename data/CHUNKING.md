# 코퍼스 청킹 결과 (data/)

공공 SI SW 개발보안 조치 지원 에이전트용 코퍼스 원본과 공식 청킹 결과 (2026-10-28 KST 생성). 2026-10-29 페이지별 PDF 선택 코드는 후보이며 공식 JSONL은 재생성하지 않았다.

| 위치 | 내용 |
|---|---|
| `corpus/` | 코퍼스 원본 복사본 (`3차_코퍼스_원본`과 동일 구성, 저장소 미반영) |
| `chunks.jsonl` | 청크 한 줄에 하나: `chunk_id, doc_id, source_path, page, page_start, page_end, page_spans, section, chunk_index, chars, chunk_sha256, duplicate_of, text`; PDF는 페이지별 `page_sources`, OCR 포함 청크는 OCR 페이지에 한해 `ocr_conf, ocr_low_conf`도 기록 |
| `manifest.jsonl` | 문서 한 줄에 하나: `doc_id, source_path, source_url, parser, ocr, edition, chunker, chunks, chars_original, chars_kept, truncated, file_sha256` |
| `build_chunks.py` | 재생성 스크립트 (아래 "재생성" 참고) |

## 청킹 규칙 (chunker v2, 2026-10-28)
- 줄바꿈을 유지한다(표 행, 코드 블록, 항 구조가 한 줄로 합쳐지지 않음).
- 법령·행정규칙 HTML: **조(條) 단위**가 기본. `section`="제N장 ... > 제N조(제목)". 800자 넘는 조는 줄 경계에서 분할(section 동일). 첫 장/조 이전의 안내 문구(판례·연혁 메뉴, 담당부서 전화)는 제외하고 `[시행 ...]` 줄은 manifest `edition`에 보존. 짧은 조도 그대로 한 청크(조 번호 인용 우선).
- Markdown(eGovFrame): `#`/`##` 제목에서 끊고 그 안에서 최대 800자로 묶음. `section`=제목 경로.
- PDF·기타 HTML: **쪽 경계를 넘어** 줄 단위로 최대 800자. `page_start`/`page_end`(기존 `page`=page_start). 300자 미만 꼬리 청크는 같은 section 안에서 앞 청크와 병합(합 1,000자 이하).
- 800자 넘는 한 줄은 800자 단위 분할. 본문 sha256 중복은 `duplicate_of`에 먼저 나온 chunk_id를 기록(삭제하지 않음).
- 파싱: PDF=pypdf, HTML=태그 제거(스크립트·스타일 제외), Markdown=원문. 문서 전체가 OCR 대상이어도 페이지별로 비공백 200자 이상이며(KISA는 한글 비율 0.1 이상인) 페이지는 pypdf 텍스트를 유지하고, 나머지만 OCR(pypdfium2 scale 2.5 + tesseract kor+eng, `parser`=`pdf-ocr`)한다. manifest는 문서 내 출처에 따라 `pdf`, `pdf-ocr`, `pdf-hybrid`로 표시하고, PDF 청크의 `page_sources`에 각 쪽의 `pdf-text`/`pdf-ocr` 출처를 기록한다. OCR 신뢰도는 OCR 결과가 포함된 쪽만 집계한다. OCR 결과는 `ocr_cache/`에 캐시.
- manifest의 `chars_kept`는 청크 본문 글자 수 합, `chars_original`은 추출 원문 글자 수(공백·줄 정리로 차이 남), `chunker`="v2".
- 제외: `README.md`, `KISA_다운로드_목록.md`, `download_log.json`. 임베딩·인덱싱은 하지 않았음.
- 출처 URL이 없는 5건: kisa/repost 1, mybatis 2, nia 2(다운로드 로그에 없음).

## 잡음 정리 (2026-11-12, 경계·ID 유지)
- `clean_chunk_noise.py`가 `chunks.jsonl` 본문에서 세로 목차(한 글자씩 끊긴 장 제목 줄 묶음)와 반복 쪽 머리말 줄을 지운다. 청크 경계, `chunk_id`, 행 순서는 그대로 두고 `text`·`chars`·`chunk_sha256`·`page_spans`만 새 본문 기준으로 다시 쓴다.
- 머리말 꼴은 `chunk_noise_headers.json`에 문서별로 고정했다(6개 문서, 16개). 다시 만들려면 `find_header_keys()`를 원본 청크에 돌린다.
- 대상은 고유 청크 13,234개 중 870개다(doc-0690 344, doc-0695 150, doc-0696 123, doc-0698 89, doc-0694 78, doc-0697 64, doc-0685 22). 바뀐 청크만 `voyageai/voyage-4`로 다시 임베딩해 `emb_api/`의 같은 행에 넣는다.
- `manifest.jsonl`은 바꾸지 않는다. 동결 평가셋의 `corpus_version`과 데모 녹화의 manifest 해시를 지키기 위해서다. 그래서 위 7개 문서의 `chars_kept`는 정리 전 값으로 남는다.
- 근거(2026-11-12 비공식 측정, 자세한 값은 도입 PR 본문): 검색 단계는 효과 없음, 그래프 50×5는 v3 묶음 인용 중앙 23→24, #31 0/5→5/5였다.

## 재생성
- 이 폴더(`3차 플젝 청킹`): `python3 -I build_chunks.py --docs docs --out chunks` (입력은 `docs/`, 출력은 `chunks/`). `--src` 원본 폴더가 없으면 `--docs` 복사본을 입력으로 쓴다. 이 방식으로 다시 돌려 청크 13,494개(고유 13,234)가 같게 나오는 것을 확인했다(OCR 캐시 사용, 약 90초).
- `3차 플젝 main/data/`: `python3 -I build_chunks.py` (입력 `corpus/`, 출력 `data/` 직속).
- 필요: pypdf, pypdfium2, tesseract(kor).

## 입력 기준과 수치
- **기준 입력은 `docs/`(또는 `corpus/`) 복사본이다.** manifest의 754개 `file_sha256`과 모두 일치한다. 상위 원본 폴더 `3차_코퍼스_원본`의 옛 사본에는 이 중 5개(kisa/repost 1, mybatis 2, nia 2; 2026-10-28 다른 수집본에서 추가)가 없을 수 있으므로 `docs/`를 지우거나 원본으로 바꾸지 않는다.
- 원본 README의 10,352·10,857청크는 옛 방식(줄 이어붙임, 쪽 단위 분할 없음, 추가 5건 전/후)의 값이라 직접 비교하지 않는다. v2의 고유 청크는 13,234개이며 요인별 분해는 하지 않았다.

## 알려진 한계 (2차 보완 반영)
- `source_url`: 754건 모두 채움. KISA 23건은 문서별 **게시물 주소**(`kisa.or.kr/.../form?postSeq=N`), 법령은 law.go.kr 주소, 추가 5건은 `source_overrides.json`(수동 수집 기록, 원본 sha256 일치 확인)에서 가져왔다. 직접 다운로드 주소 `download_url`은 확인된 7건(KISA 5, NIA 2)만 있고 나머지는 null(KISA 사이트가 스크립트 접근을 막아 자동 확인 불가).
- 공식 v2 JSONL의 OCR 10건은 쪽마다 Tesseract 평균 신뢰도를 `ocr_conf`(청크), `ocr_conf_mean`·`ocr_low_conf_pages`(manifest)로 기록한다. 65 미만 쪽은 `ocr_low_conf=true`(441개 OCR 청크 중 10개). 확인된 반복 오인식("한국인터넷진흥원"→"인국인터넷진흥원")만 정규식으로 보정(4건, manifest `ocr_fixes`). 2026-10-29 D1에서 네 파서 표본을 시각 대조했고 OCR PDF 표 오류를 확인했다. 페이지별 선택은 후보 코드에 반영했으며 공식 JSONL에 미승격 상태다. **신뢰도는 품질 보증이 아니다**: 그림이 글자로 읽힌 부분(예: `2019_패스워드_선택_및_이용_안내서`의 이진 숫자 그림)은 신뢰도가 높게 나올 수 있다. 전체 코퍼스 시각 검수는 하지 않았다.
- 쪽 정보: 여러 쪽에 걸친 청크(3,611개)는 `page_spans`([{page, start, end}], `text` 안의 글자 위치)로 줄별 쪽을 알 수 있다.
- 조문 형식이 아닌 고시(`주요정보통신기반시설 취약점 분석·평가 기준`)는 "N. 제목" 단위 section으로 자른다.
- 검색 품질과 크기 비교는 아래 "크기 비교"와 [EVAL_REPORT 5장](../EVAL_REPORT.md)을 본다. 크기별 답변 근거 충분성은 아직 확인하지 않았다.

## 11/10 크기 진단

기존 고유 청크를 메모리에서 최대 400자로 재분할하고, BM25와 동결 v2 관련 25건을 고정해 비교했다. 원래 청크 ID로 환산한 Recall@5는 0.388 → 0.328, MRR@5는 0.326 → 0.267이었다. 공식 청크는 유지했다. 원문을 다시 파싱한 크기 비교와 실제 조각의 답변 근거 충분성은 별도 검증 대상이다. [사전 등록](../evals/PREREGISTER.md) · [문항별 원시 결과](../evals/results/chunk_400_probe_v2_20261110.jsonl)

## 11/11 크기 비교 (원문 재파싱, CHUNK-02)

원문 754건을 이 스크립트로 다시 파싱하면서 `MAXC`만 500·800·1,200자로 바꿨다(병합 기준은 같은 비율). BM25, 동결 v2 관련 25건, 상위 5개 고정. 800자 재생성은 공식 청크와 건수·ID가 같고 본문 3건(OCR 문서 1건의 페이지별 파서 선택 차이)만 달랐다.

| 최대 길이 | 고유 청크 | Recall@5 | MRR@5 | 상위 5개 평균 글자 수 |
|---|---:|---:|---:|---:|
| 500자 | 19,485 | 0.248 | 0.317 | 2,374 |
| **800자 (현행)** | 13,234 | **0.388** | **0.326** | 3,778 |
| 1,200자 | 10,000 | 0.348 | 0.333 | 5,659 |

두 후보 모두 현행보다 Recall@5가 낮아 800자를 유지한다. 25문항이라 차이는 통계적으로 구별되지 않는다. [EVAL_REPORT 5-4](../EVAL_REPORT.md) · [원시 결과](../evals/results/chunk_rebuild_probe_v2_20261111.jsonl)

## 청크 해시 규칙과 확인 방법 (2026-11-16 확인)

- `chunk_sha256` = `sha256(text.encode("utf-8"))`. `text`를 정규화하지 않고 그대로 쓴다. 본문 줄바꿈은 LF(`\n`)뿐이고, CR(`\r`)이 든 청크는 0개다.
- `main` `0e074f9` 기준으로 13,494행 모두 재계산값과 일치한다. 서로 다른 해시는 13,234개, 문서는 754건이다. `chunks.jsonl` 파일 전체의 sha256은 `07fd4a57bd8693d00f9b02094687bca582a2691d6b0394b749e283a6bfc7229a`이다.
- 청크별 해시 목록은 `chunks.jsonl`의 `chunk_id`·`chunk_sha256` 필드가 정본이다. 아래 한 줄로 다시 계산해 대조한다. 출력은 행 수, 일치 수, 고유 해시 수 순서다.

```bash
python3 -c "import json,hashlib;r=[json.loads(l) for l in open('data/chunks.jsonl',encoding='utf-8')];print(len(r),sum(hashlib.sha256(x['text'].encode('utf-8')).hexdigest()==x['chunk_sha256'] for x in r),len({x['chunk_sha256'] for x in r}))"
```
