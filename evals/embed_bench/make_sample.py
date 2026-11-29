"""조 코퍼스(한국어 원본)에서 청크를 만들어 100건을 고정 시드로 뽑는다.

청킹 규칙: 줄을 이어붙여 500자 이상이 되면 끊고, 한 줄이 800자를 넘으면 800자로 자른다.
출처 비율은 후보 청크 풀 크기에 비례한다. 읽기 전용이며 원본은 수정하지 않는다.
"""
import hashlib, json, random, re, sys
from pathlib import Path
from bs4 import BeautifulSoup
from pypdf import PdfReader

ROOT = Path("/Users/kkwakbab/Sync/Kwak/3차_코퍼스_원본")
OUT = Path(__file__).parent / "sample_100.jsonl"
SEED, N = 42, 100


def chunk(text):
    out, buf = [], ""
    for line in (l.strip() for l in text.splitlines()):
        if not line:
            continue
        while len(line) > 800:
            out.append(line[:800]); line = line[800:]
        buf = f"{buf} {line}".strip()
        if len(buf) >= 500:
            out.append(buf); buf = ""
    if len(buf) >= 100:
        out.append(buf)
    return out


def read(p):
    if p.suffix == ".pdf":
        try:
            return "\n".join((pg.extract_text() or "") for pg in PdfReader(p).pages)
        except Exception as e:
            print("skip", p.name, e, file=sys.stderr); return ""
    if p.suffix in (".html", ".htm"):
        return BeautifulSoup(p.read_text(errors="ignore"), "html.parser").get_text("\n")
    return p.read_text(errors="ignore")


groups = {
    "egovframe": list((ROOT / "egovframe-docs").rglob("*.md")),
    "kisa": [p for d in ("guideline", "privacy", "repost") for p in (ROOT / "kisa" / d).glob("*.pdf")],
    "law": list((ROOT / "law" / "law").glob("*.html")) + list((ROOT / "law" / "rule").glob("*.html")),
    "nia": list((ROOT / "nia").glob("*.pdf")),
    "mybatis": list((ROOT / "mybatis").glob("*.html")),
}
pool, seen = [], set()
for g, files in groups.items():
    for p in sorted(files):
        for c in chunk(read(p)):
            h = hashlib.sha256(c.encode()).hexdigest()
            if h in seen:
                continue
            seen.add(h)
            pool.append({"group": g, "doc": p.name, "text": c, "sha256": h})
    print(g, len(files), "files", sum(1 for x in pool if x["group"] == g), "chunks", file=sys.stderr)

random.seed(SEED)
sample = random.sample(pool, N)
with OUT.open("w") as f:
    for i, s in enumerate(sample):
        f.write(json.dumps({"id": i, **s}, ensure_ascii=False) + "\n")
from collections import Counter
print("pool", len(pool), "sample", Counter(s["group"] for s in sample), "avg chars", sum(len(s["text"]) for s in sample) / N)
