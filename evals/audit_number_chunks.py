"""동결 v2 정답 청크 가운데 표·수치가 든 청크를 원문과 기계 대조한다. 키·네트워크 불필요.

실행: python3 evals/audit_number_chunks.py --corpus <원문 폴더> --out <결과.jsonl>
  <원문 폴더>는 manifest.jsonl의 source_path가 가리키는 원본(data/corpus/, 저장소에는 올리지 않음)이다.

대상(결과를 보기 전에 정한 규칙)
- 동결 v2(evals/dataset_v2.jsonl, 해시 확인)의 gold_chunks 중 원문이 PDF·HTML인 청크.
- 그중 본문 숫자 10자 이상이거나, 짧은 줄(1~6자) 또는 '|'로 보이는 표 칸이 3개 이상인 청크.

대조 방법
- 원문 파일 SHA-256이 manifest의 file_sha256과 같은지 먼저 확인한다.
- 독립 추출: PDF는 공식 파서(pypdf)와 다른 pypdfium2로 청크의 page_start~page_end 쪽 텍스트를 뽑는다.
  HTML은 공식 파서와 다른 html.parser 기반 추출로 문서 전체 텍스트를 뽑는다.
- 청크에서 숫자가 든 줄마다 공백을 모두 지운 문자열이 독립 추출 텍스트(공백 제거)에 그대로 있는지 본다.
- 숫자 토큰(연속 숫자, 소수점·쉼표 포함)마다 독립 추출 텍스트에 있는지도 센다.
- 청크 본문의 NUL 문자(\x00, 공백이 잘못 추출된 흔적) 개수를 센다.
없는 줄은 '확인 필요'로 남기고, 원문 쪽 이미지를 사람이 보고 판정한다(결과 README).
"""
import argparse
import hashlib
import html.parser
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIGITS_MIN, TABLE_CELLS_MIN = 10, 3
_NUM = re.compile(r"\d+(?:[.,]\d+)*")
_WS = re.compile(r"\s+")


def is_number_chunk(text):
    cells = text.count("|") + len(re.findall(r"(?m)^\S{1,6}$", text))
    return len(re.findall(r"\d", text)) >= DIGITS_MIN or cells >= TABLE_CELLS_MIN


class _Text(html.parser.HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        self.skip += tag in ("script", "style")
        self.parts.append("\n")

    def handle_endtag(self, tag):
        self.skip -= tag in ("script", "style")

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def independent_text(path, parser, page_start, page_end):
    if parser.startswith("pdf"):
        import pypdfium2
        pdf = pypdfium2.PdfDocument(str(path))
        try:
            return "\n".join(pdf[i].get_textpage().get_text_range() for i in range(page_start - 1, page_end))
        finally:
            pdf.close()
    p = _Text()
    p.feed(path.read_text(encoding="utf-8", errors="replace"))
    return html.unescape("".join(p.parts))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    frozen = json.loads((ROOT / "evals/FROZEN.json").read_text(encoding="utf-8"))["dataset_v2.jsonl"]["sha256"]
    raw = (ROOT / "evals/dataset_v2.jsonl").read_bytes()
    if hashlib.sha256(raw).hexdigest() != frozen:
        raise SystemExit("dataset_v2.jsonl 해시가 FROZEN.json과 다릅니다")
    gold = {c for r in map(json.loads, raw.decode().splitlines()) for c in (r.get("gold_chunks") or [])}
    manifest = {r["doc_id"]: r for r in map(json.loads, (ROOT / "data/manifest.jsonl").read_text(encoding="utf-8").splitlines())}
    chunks = {r["chunk_id"]: r for r in map(json.loads, (ROOT / "data/chunks.jsonl").read_text(encoding="utf-8").splitlines())}
    out = []
    for cid in sorted(gold):
        c, m = chunks[cid], manifest[chunks[cid]["doc_id"]]
        if m["parser"] == "markdown" or not is_number_chunk(c["text"]):
            continue
        path = Path(args.corpus) / m["source_path"]
        sha_ok = hashlib.sha256(path.read_bytes()).hexdigest() == m["file_sha256"]
        ref = independent_text(path, m["parser"], c.get("page_start") or 1, c.get("page_end") or 1)
        ref_flat = _WS.sub("", ref.replace("\x00", ""))
        lines = [ln.replace("\x00", "") for ln in c["text"].splitlines() if re.search(r"\d", ln)]
        missing_lines = [ln for ln in lines if _WS.sub("", ln) not in ref_flat]
        nums = _NUM.findall(c["text"])
        missing_nums = sorted({n for n in nums if n not in ref_flat})
        out.append({
            "chunk_id": cid, "doc_id": c["doc_id"], "source_path": m["source_path"], "parser": m["parser"],
            "page_start": c.get("page_start"), "page_end": c.get("page_end"), "file_sha256_match": sha_ok,
            "number_lines": len(lines), "number_lines_found": len(lines) - len(missing_lines),
            "number_tokens": len(nums), "number_tokens_missing": missing_nums, "lines_to_check": missing_lines,
            "nul_chars": c["text"].count("\x00"),
        })
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in out), encoding="utf-8")
    flagged = [r["chunk_id"] for r in out if r["lines_to_check"] or r["number_tokens_missing"] or r["nul_chars"] or not r["file_sha256_match"]]
    print(f"대상 {len(out)}개, 숫자 줄 {sum(r['number_lines'] for r in out)}개 중 일치 "
          f"{sum(r['number_lines_found'] for r in out)}개, 확인 필요 청크 {len(flagged)}개: {flagged}")


if __name__ == "__main__":
    main()
