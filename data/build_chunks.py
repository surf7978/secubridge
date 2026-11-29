"""코퍼스 원본 -> 청킹 (G3), chunker v2.
실행: python3 -I build_chunks.py [--src 원본폴더] [--docs 문서복사폴더] [--out jsonl 출력폴더]
  --src 기본값(원본 폴더)이 없으면 --docs 복사본을 입력으로 쓴다. 이 폴더(3차 플젝 청킹)에서는 `--docs docs --out chunks`.

청킹 규칙 (v2)
- 줄바꿈을 유지한다(표 행, 코드 블록, 항 구조가 한 줄로 합쳐지지 않음).
- 법령·행정규칙 HTML: 조(條) 단위가 기본 단위. 청크마다 section="제N장 ... > 제N조(제목)". 800자 넘는 조는 줄 경계에서 분할(section 동일).
- Markdown: # / ## 제목에서 끊고, 그 안에서 줄 단위로 최대 800자까지 묶는다. section=제목 경로.
- PDF·기타 HTML: 쪽 경계를 넘어 줄 단위로 최대 800자까지 묶는다(page_start/page_end). 300자 미만 꼬리 청크는 앞 청크와 병합(합 1,000자 이하, 같은 section).
- 800자 넘는 한 줄은 800자 단위 분할. 본문 sha256 중복은 duplicate_of로 표시(삭제하지 않음).
- 스캔본·깨진 텍스트 층 PDF는 pypdfium2(scale 2.5) + tesseract kor+eng OCR. OCR 결과는 <out>/ocr_cache/에 캐시."""
import argparse, glob, hashlib, html, json, os, re, shutil, subprocess, tempfile, unicodedata
from concurrent.futures import ProcessPoolExecutor
from html.parser import HTMLParser
import pypdfium2 as pdfium
from pypdf import PdfReader

HERE = os.path.dirname(os.path.abspath(__file__))
MAXC, MERGE_BELOW, MERGE_MAX = 800, 300, 1000
SKIP = {"README.md", "KISA_다운로드_목록.md", "download_log.json"}
NFC = lambda s: unicodedata.normalize("NFC", s)

def sha(b): return hashlib.sha256(b).hexdigest()

# ---------- 파싱 ----------
class T(HTMLParser):
    def __init__(s): super().__init__(); s.o = []; s.skip = 0
    def handle_starttag(s, t, a):
        if t in ("script", "style"): s.skip += 1
        if t in ("p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "pre"): s.o.append("\n")
    def handle_endtag(s, t):
        if t in ("script", "style"): s.skip -= 1
    def handle_data(s, d):
        if not s.skip: s.o.append(d)

def html_lines(path):
    p = T(); p.feed(open(path, encoding="utf-8", errors="ignore").read())
    ls = [re.sub(r"[ \t ]+", " ", l).strip() for l in html.unescape("".join(p.o)).splitlines()]
    return [l for l in ls if l]

def pdf_lines(pages):
    out = []
    for pg, text in pages:
        for l in text.splitlines():
            l = re.sub(r"[ \t ]+", " ", l).strip()
            if l: out.append((l, pg))
    return out

LOWCONF = 65  # 쪽 평균 신뢰도(tesseract 0~100)가 이 값 미만이면 저신뢰 쪽
OCR_FIXES = [(re.compile("[인안]국인터넷진흥원"), "한국인터넷진흥원")]  # 확인된 반복 오인식만 보정

def ocr_page(args):
    path, i = args
    img = pdfium.PdfDocument(path)[i].render(scale=2.5).to_pil()
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "p.png"); img.save(p)
        subprocess.run(["tesseract", p, os.path.join(d, "o"), "-l", "kor+eng", "--psm", "3", "txt", "tsv"],
                       capture_output=True, text=True, env={**os.environ, "OMP_THREAD_LIMIT": "1"})
        text = open(os.path.join(d, "o.txt"), encoding="utf-8").read()
        cs = []
        for l in open(os.path.join(d, "o.tsv"), encoding="utf-8").read().splitlines()[1:]:
            x = l.split("\t")
            if len(x) == 12 and x[11].strip() and float(x[10]) >= 0: cs.append(float(x[10]))
    return i, text, round(sum(cs) / len(cs), 1) if cs else 0.0

def fix_ocr(text):
    n = 0
    for rx, to in OCR_FIXES: text, k = rx.subn(to, text); n += k
    return text, n

def hangul_ratio(t):
    return len(re.findall("[가-힣]", t)) / max(1, len(re.sub(r"\s", "", t)))

def usable_pdf_text(text, rel):
    """문서 단위 OCR 대상 PDF에서도 페이지별 유효 텍스트 층을 판정한다."""
    is_kisa = rel.replace("\\", "/").startswith("kisa/")
    return len(text.strip()) >= 200 and not (is_kisa and hangul_ratio(text) < 0.1)

def select_pdf_pages(native_pages, ocr_pages, rel):
    """유효한 pypdf 페이지는 보존하고 나머지 페이지만 OCR 결과를 선택한다."""
    if len(native_pages) != len(ocr_pages):
        raise ValueError("PDF_PAGE_COUNT_MISMATCH")
    pages, sources = [], []
    for (native_no, native_text), (ocr_no, ocr_text) in zip(native_pages, ocr_pages):
        if native_no != ocr_no:
            raise ValueError("PDF_PAGE_NUMBER_MISMATCH")
        use_native = usable_pdf_text(native_text, rel)
        pages.append((native_no, native_text if use_native else ocr_text))
        sources.append({"page": native_no, "parser": "pdf-text" if use_native else "pdf-ocr"})
    return pages, sources

def pdf_parser_kind(page_sources):
    kinds = {source["parser"] for source in page_sources}
    if not kinds: return "pdf"
    if kinds == {"pdf-text"}: return "pdf"
    if kinds == {"pdf-ocr"}: return "pdf-ocr"
    return "pdf-hybrid"

def chunk_page_sources(spans, page_sources):
    """청크의 페이지 범위에 대응하는 실제 파서 출처를 반환한다."""
    if not spans: return []
    source_by_page = {source["page"]: source["parser"] for source in page_sources}
    out = []
    for span in spans:
        page = span["page"]
        if page not in source_by_page:
            raise ValueError(f"PDF_PAGE_SOURCE_MISSING: {page}")
        out.append({"page": page, "parser": source_by_page[page]})
    return out

# ---------- 청킹 ----------
def split_long(line):
    return [line[i:i + MAXC] for i in range(0, len(line), MAXC)] or [line]

def tlen(lns): return sum(len(t) + 1 for t, _ in lns) - 1

def pack(lines, section=None):
    """lines: [(text, page)] -> [dict(lns, section)] 줄바꿈 유지, 최대 800자. lns=[(줄, 쪽)]."""
    out, buf = [], []
    for text, pg in lines:
        for part in split_long(text):
            if buf and tlen(buf) + 1 + len(part) > MAXC:
                out.append({"lns": buf, "section": section}); buf = []
            buf.append((part, pg))
    if buf: out.append({"lns": buf, "section": section})
    return out

def merge_small(chunks):
    out = []
    for c in chunks:
        if out and tlen(c["lns"]) < MERGE_BELOW and out[-1]["section"] == c["section"] \
                and tlen(out[-1]["lns"]) + 1 + tlen(c["lns"]) <= MERGE_MAX:
            out[-1]["lns"] = out[-1]["lns"] + c["lns"]
        else: out.append(c)
    return out

def finish(c):
    """-> text, page_start, page_end, page_spans(쪽별 글자 위치, 쪽이 있는 경우만)."""
    text = "\n".join(t for t, _ in c["lns"])
    pages = [p for _, p in c["lns"]]
    if pages[0] is None: return text, None, None, None
    spans, off = [], 0
    for t, p in c["lns"]:
        if spans and spans[-1]["page"] == p: spans[-1]["end"] = off + len(t)
        else: spans.append({"page": p, "start": off, "end": off + len(t)})
        off += len(t) + 1
    return text, pages[0], pages[-1], spans

ART = re.compile(r"^제\d+조(의\d+)?\(")
CH = re.compile(r"^제\d+(장|절)\s")

def chunk_law(lines):
    """조 단위. 첫 장/조 이전의 안내 문구(판례·연혁 메뉴, 담당부서 전화)는 버리고 [시행 ...] 줄만 edition으로 보존."""
    start = next((i for i, l in enumerate(lines) if ART.match(l) or CH.match(l)), None)
    if start is None:  # 조문 형식이 아닌 고시(예: "1. 취약점 분석ㆍ평가 개요"): 번호 제목 단위
        return chunk_numbered(lines)
    edition = next((l for l in lines[:start] if l.startswith("[시행")), None)
    chapter, arts, cur = None, [], None
    for l in lines[start:]:
        if CH.match(l): chapter = l; cur = None; continue
        if ART.match(l):
            title = re.match(r"^(제\d+조(의\d+)?\([^)]*\))", l)
            cur = {"section": " > ".join(x for x in (chapter, title.group(1) if title else l[:30]) if x), "lines": []}
            arts.append(cur)
        if cur is None: cur = {"section": chapter, "lines": []}; arts.append(cur)
        cur["lines"].append(l)
    out = []
    for a in arts: out += pack([(l, None) for l in a["lines"]], a["section"])
    return out, edition

NUMHEAD = re.compile(r"^\d{1,2}\.\s+\S.{0,60}$")

def chunk_numbered(lines):
    title = lines[0] if lines else None
    edition = next((l for l in lines if l.startswith("[시행")), None)
    secs, cur = [], {"section": title, "lines": []}
    secs.append(cur)
    for l in lines:
        if NUMHEAD.match(l):
            cur = {"section": f"{title} > {l}" if title else l, "lines": []}; secs.append(cur)
        cur["lines"].append((l, None))
    out = []
    for s in secs: out += pack(s["lines"], s["section"])
    return out, edition

def chunk_md(text):
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    title = None
    if m:
        t = re.search(r"^title:\s*(.+)$", m.group(1), re.M); title = t.group(1).strip().strip("\"'") if t else None
        text = text[m.end():]
    stack, infence = [], False
    cur = {"section": title, "lines": []}; secs = [cur]
    for raw in text.splitlines():
        line = raw.rstrip()
        if line.lstrip().startswith("```"): infence = not infence
        h = None if infence else re.match(r"^(#{1,6})\s+(.*)$", line)
        if h:
            lvl = len(h.group(1)); stack = [s for s in stack if s[0] < lvl] + [(lvl, h.group(2).strip())]
            if lvl <= 2:
                cur = {"section": " > ".join(([title] if title else []) + [s[1] for s in stack]), "lines": []}
                secs.append(cur)
        if line.strip() or infence: cur["lines"].append((line, None))
    out = []
    for s in secs: out += pack(s["lines"], s["section"])
    return out

# ---------- 메인 ----------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default="/Users/kkwakbab/Sync/Kwak/3차_코퍼스_원본")
    ap.add_argument("--docs", default=os.path.join(HERE, "corpus"))
    ap.add_argument("--out", default=HERE)
    a = ap.parse_args()
    SRC, OUT = (a.src if os.path.isdir(a.src) else a.docs), a.out  # --src가 없으면 --docs 복사본을 입력으로 사용
    os.makedirs(os.path.join(OUT, "ocr_cache"), exist_ok=True)
    if not os.path.isdir(a.docs):
        shutil.copytree(SRC, a.docs, ignore=shutil.ignore_patterns(".DS_Store"))
    files = sorted(f for f in glob.glob(SRC + "/**/*", recursive=True)
                   if os.path.isfile(f) and NFC(os.path.basename(f)) not in SKIP and not f.endswith(".DS_Store"))
    urls, dl = {}, {}
    ov = os.path.join(HERE, "source_overrides.json")  # 문서별 출처·직접 다운로드 주소(수동 수집 기록)
    for k, v in (json.load(open(ov, encoding="utf-8")) if os.path.exists(ov) else {}).items():
        urls[NFC(k)] = v.get("source_url"); dl[NFC(k)] = v.get("download_url")
    for log in ("kisa", "law"):
        for r in json.load(open(f"{SRC}/{log}/download_log.json"))["rows"]:
            key = r["file"] if r["file"].startswith(("law/", "kisa/")) else f"kisa/{r['folder']}/{r['file']}"
            urls.setdefault(NFC(key), r.get("url") or r.get("board"))
    docs, jobs = [], []
    for f in files:
        rel = os.path.relpath(f, SRC).replace(os.sep, "/")
        if f.endswith(".pdf"):
            native_pages = [(i + 1, p.extract_text() or "") for i, p in enumerate(PdfReader(f).pages)]
            full = "\n".join(t for _, t in native_pages)
            need = len(full.strip()) < 200 or (rel.startswith("kisa/") and hangul_ratio(full) < 0.1)
            cache = os.path.join(OUT, "ocr_cache", sha(open(f, "rb").read()) + ".v2.json")
            cached = need and os.path.exists(cache)
            confs, fixes = None, 0
            if cached:
                cj = json.load(open(cache, encoding="utf-8"))
                ocr_pages = [(i + 1, p["text"]) for i, p in enumerate(cj["pages"])]
                if len(ocr_pages) != len(native_pages):
                    raise ValueError(f"OCR_PAGE_COUNT_MISMATCH: {rel}")
                pages, page_sources = select_pdf_pages(native_pages, ocr_pages, rel)
                confs = [p["conf"] for p in cj["pages"]]
                fixes = cj.get("fixes", 0)
            else:
                pages = native_pages
                page_sources = ([{"page": p, "parser": "pdf-text"} for p, _ in native_pages]
                                if not need else None)
            docs.append({"rel": rel, "f": f,
                         "kind": pdf_parser_kind(page_sources) if page_sources is not None else ("pdf-ocr" if need else "pdf"),
                         "ocr": any(s["parser"] == "pdf-ocr" for s in page_sources) if page_sources is not None else need,
                         "pages": pages, "native_pages": native_pages, "page_sources": page_sources,
                         "cache": cache, "todo": need and not cached, "confs": confs, "fixes": fixes})
            if need and not cached: jobs += [(f, i) for i in range(len(pages))]
        elif f.endswith(".html"):
            docs.append({"rel": rel, "f": f, "kind": "html", "ocr": False, "lines": html_lines(f)})
        elif f.endswith(".md"):
            docs.append({"rel": rel, "f": f, "kind": "markdown", "ocr": False,
                         "text": open(f, encoding="utf-8", errors="ignore").read()})
    print("OCR 페이지:", len(jobs), flush=True)
    if jobs:
        res = {}
        with ProcessPoolExecutor(9) as ex:
            for n, (job, (i, txt, cf_)) in enumerate(zip(jobs, ex.map(ocr_page, jobs, chunksize=2))):
                res[(job[0], i)] = (txt, cf_)
                if n % 100 == 0: print("OCR", n, "/", len(jobs), flush=True)
        for d in docs:
            if d.get("todo"):
                fx, d["confs"] = 0, []
                ocr_pages = []
                for i in range(len(d["pages"])):
                    t, cf_ = res[(d["f"], i)]; t, n_ = fix_ocr(t); fx += n_
                    ocr_pages.append((i + 1, t)); d["confs"].append(cf_)
                d["pages"], d["page_sources"] = select_pdf_pages(d["native_pages"], ocr_pages, d["rel"])
                d["kind"] = pdf_parser_kind(d["page_sources"])
                d["ocr"] = any(s["parser"] == "pdf-ocr" for s in d["page_sources"])
                d["fixes"] = fx
                json.dump({"fixes": fx, "pages": [{"text": t, "conf": c} for (_, t), c in zip(ocr_pages, d["confs"])]},
                          open(d["cache"], "w", encoding="utf-8"), ensure_ascii=False)
    seen = {}
    with open(os.path.join(OUT, "chunks.jsonl"), "w", encoding="utf-8") as cf, \
         open(os.path.join(OUT, "manifest.jsonl"), "w", encoding="utf-8") as mf:
        for n, d in enumerate(docs, 1):
            doc_id, rel, edition = f"doc-{n:04d}", d["rel"], None
            if d["kind"].startswith("pdf"):
                chunks = merge_small(pack(pdf_lines(d["pages"])))
                chars = sum(len(t) for _, t in d["pages"])
            elif d["kind"] == "html":
                chars = sum(len(l) for l in d["lines"])
                if rel.startswith(("law/law/", "law/rule/")): chunks, edition = chunk_law(d["lines"])
                else: chunks = merge_small(pack([(l, None) for l in d["lines"]]))
            else:
                chars = len(d["text"]); chunks = merge_small(chunk_md(d["text"]))
            kept, confs = 0, d.get("confs")
            for k, c in enumerate(chunks, 1):
                text, ps, pe, spans = finish(c)
                h = sha(text.encode()); cid = f"{doc_id}-c{k:05d}"; kept += len(text)
                rec = {"chunk_id": cid, "doc_id": doc_id, "source_path": rel, "page": ps,
                       "page_start": ps, "page_end": pe, "page_spans": spans, "section": c["section"],
                       "chunk_index": k, "chars": len(text), "chunk_sha256": h,
                       "duplicate_of": seen.get(h), "text": text}
                if d.get("page_sources") is not None:
                    rec["page_sources"] = chunk_page_sources(spans, d["page_sources"])
                if confs and d.get("page_sources"):
                    source_by_page = {source["page"]: source["parser"] for source in d["page_sources"]}
                    chunk_pages = [span["page"] for span in spans or []]
                    ocr_pages = [p for p in chunk_pages if source_by_page.get(p) == "pdf-ocr"]
                    if ocr_pages:
                        pc = [confs[p - 1] for p in ocr_pages]
                        rec["ocr_conf"] = round(sum(pc) / len(pc), 1)
                        rec["ocr_low_conf"] = rec["ocr_conf"] < LOWCONF
                cf.write(json.dumps(rec, ensure_ascii=False) + "\n")
                seen.setdefault(h, cid)
            url = ("https://github.com/eGovFramework/egovframe-docs/blob/main/" + rel[len("egovframe-docs/"):]
                   if rel.startswith("egovframe-docs/") else urls.get(NFC(rel)))
            ocr_page_nums = [s["page"] for s in d.get("page_sources", []) if s["parser"] == "pdf-ocr"]
            used_confs = [confs[p - 1] for p in ocr_page_nums] if confs else []
            mf.write(json.dumps({"doc_id": doc_id, "source_path": rel, "source_url": url, "download_url": dl.get(NFC(rel)), "collected_at": "2026-10-27",
                                 "parser": d["kind"], "ocr": d["ocr"], "edition": edition, "chunker": "v2",
                                 "ocr_conf_mean": round(sum(used_confs) / len(used_confs), 1) if used_confs else None,
                                 "ocr_low_conf_pages": sum(c < LOWCONF for c in used_confs) if used_confs else None,
                                 "ocr_fixes": d.get("fixes") or None,
                                 "chunks": len(chunks), "chars_original": chars, "chars_kept": kept, "truncated": False,
                                 "file_sha256": sha(open(d["f"], "rb").read())}, ensure_ascii=False) + "\n")
    total = sum(1 for _ in open(os.path.join(OUT, "chunks.jsonl")))
    print(f"문서 {len(docs)}건, 전체 청크 {total}, 서로 다른 청크 {len(seen)}")

if __name__ == "__main__":
    main()
