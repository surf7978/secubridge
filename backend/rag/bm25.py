"""팀 공식 청크 로더와 평가·서비스가 공유하는 기존 BM25 계산."""
import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path


def load_chunks(path: Path) -> list[dict]:
    with Path(path).open(encoding="utf-8-sig") as handle:
        rows = [json.loads(line) for line in handle if line.strip()]
    selected, ids = [], set()
    for row in rows:
        if not isinstance(row, dict) or not {"chunk_id", "doc_id", "text", "duplicate_of"} <= row.keys():
            raise ValueError("CORPUS_FIELDS_REQUIRED")
        if any(not isinstance(row[key], str) or not row[key].strip() for key in ("chunk_id", "doc_id", "text")):
            raise ValueError("CORPUS_ID_OR_TEXT_INVALID")
        if row["chunk_id"] in ids:
            raise ValueError("CORPUS_DUPLICATE_ID")
        ids.add(row["chunk_id"])
        if row["duplicate_of"] is None:
            selected.append(row)
    if not selected:
        raise ValueError("CORPUS_EMPTY")
    return selected


def ngram(text: str, n: int = 2) -> list[str]:
    s = re.sub(r"[^0-9A-Za-z가-힣]+", " ", text.lower())
    out: list[str] = []
    for w in s.split():
        out += [w[i : i + n] for i in range(len(w) - n + 1)] or [w]
    return out

class BM25:
    def __init__(self, chunks: list[dict], k1: float = 1.5, b: float = 0.75):
        self.ids = [c["chunk_id"] for c in chunks]
        self.k1, self.b = k1, b
        self.post: dict[str, list[tuple[int, int]]] = defaultdict(list)
        self.dl = []
        for i, c in enumerate(chunks):
            tf = Counter(ngram(c["text"]))
            self.dl.append(sum(tf.values()))
            for t, f in tf.items():
                self.post[t].append((i, f))
        self.n, self.avg = len(chunks), sum(self.dl) / len(chunks)

    def search(self, q: str, k: int = 10) -> list[tuple[str, float]]:
        score: dict[int, float] = defaultdict(float)
        # Stable traversal keeps floating-point sums and retrieval snapshots reproducible
        # across Python processes with different hash seeds.
        for t in sorted(set(ngram(q))):
            plist = self.post.get(t)
            if not plist:
                continue
            idf = math.log((self.n - len(plist) + 0.5) / (len(plist) + 0.5) + 1)
            for i, f in plist:
                score[i] += idf * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * self.dl[i] / self.avg))
        top = sorted(score.items(), key=lambda x: -x[1])[:k]
        return [(self.ids[i], s) for i, s in top]
