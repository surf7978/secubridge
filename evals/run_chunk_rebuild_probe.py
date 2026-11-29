"""CHUNK-02: 원문을 다른 최대 길이로 다시 청킹한 결과를 BM25로 비교한다.

크기마다 청크 ID가 달라지므로, 상위 5개 새 청크가 공식 청크를 "포함"하는지로 환산한다.
포함 기준: 같은 source_path에서 공백을 뺀 문자 8-gram을 두 청크 중 작은 쪽의 50% 이상 공유.
외부 호출 없음. 사용:
  python -m evals.run_chunk_rebuild_probe --output <jsonl> --condition 800=<dir> --condition 500=<dir> ...
각 <dir>에는 data/build_chunks.py가 만든 chunks.jsonl이 있어야 한다.
"""
import argparse
import json
import re
from collections import defaultdict
from pathlib import Path
from statistics import mean

from backend.rag.bm25 import BM25, load_chunks
from backend.services.artifact_identity import sha256_utf8_lf
from evals.metrics_groups import group_recall_at_k

ROOT = Path(__file__).resolve().parents[1]
OFFICIAL = ROOT / "data/chunks.jsonl"
MANIFEST = ROOT / "data/manifest.jsonl"
V2 = ROOT / "evals/dataset_v2.jsonl"
V3 = ROOT / "evals/dataset_v3.jsonl"
TOP_K, GRAM, THRESHOLD = 5, 8, 0.5


def _grams(text: str) -> set[str]:
    s = re.sub(r"\s+", "", text)
    return {s[i:i + GRAM] for i in range(len(s) - GRAM + 1)} or {s}


def _check_frozen(path: Path) -> list[dict]:
    frozen = json.loads((path.parent / "FROZEN.json").read_text(encoding="utf-8"))[path.name]
    if sha256_utf8_lf(path) != frozen["sha256"]:
        raise ValueError(f"FROZEN_DATASET_MISMATCH: {path.name}")
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


class Projector:
    """새 청크 → 그 청크가 포함하는 공식 청크 ID 집합."""

    def __init__(self, official: list[dict]):
        self.by_source: dict[str, list[tuple[str, set[str]]]] = defaultdict(list)
        for row in official:
            self.by_source[row["source_path"]].append((row["chunk_id"], _grams(row["text"])))

    def covers(self, chunk: dict) -> set[str]:
        grams = _grams(chunk["text"])
        hit = set()
        for chunk_id, other in self.by_source.get(chunk["source_path"], []):
            shared = len(grams & other)
            if shared and shared >= THRESHOLD * min(len(grams), len(other)):
                hit.add(chunk_id)
        return hit


def _measure(covered: list[set[str]], gold: set[str], groups: list[set[str]]) -> dict:
    union = set().union(*covered) if covered else set()
    first = next((rank for rank, ids in enumerate(covered, 1) if ids & gold), None)
    # 묶음 Recall: 상위 5개가 포함한 공식 청크를 펼쳐 기존 함수를 그대로 쓴다
    flat = [cid for ids in covered for cid in sorted(ids)]
    first_group = next((rank for rank, ids in enumerate(covered, 1)
                        if ids & set().union(*groups)), None)
    return {
        "recall_at_5": len(gold & union) / len(gold),
        "mrr_at_5": 1 / first if first else 0.0,
        "group_recall_at_5": group_recall_at_k(flat, groups, len(flat)),
        "group_mrr_at_5": 1 / first_group if first_group else 0.0,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--condition", action="append", required=True,
                        help="이름=chunks.jsonl이 있는 폴더")
    args = parser.parse_args()
    v2 = [row for row in _check_frozen(V2) if row["kind"] == "relevant"]
    v3 = {row["id"]: row for row in _check_frozen(V3) if row["kind"] == "relevant"}
    official = load_chunks(OFFICIAL)
    projector = Projector(official)
    official_ids = {row["chunk_id"] for row in official}

    conditions = {}
    for item in args.condition:
        name, folder = item.split("=", 1)
        path = Path(folder) / "chunks.jsonl"
        chunks = load_chunks(path)
        conditions[name] = {"path": path, "chunks": {c["chunk_id"]: c for c in chunks},
                            "bm25": BM25(chunks)}

    cases = []
    for row in v2:
        gold = set(row["gold_chunks"])
        groups = [{g["canonical"], *(e["chunk_id"] for e in g["equivalents"])}
                  for g in v3[row["id"]]["gold_groups"]]
        if not gold <= official_ids:
            raise ValueError(f"UNKNOWN_GOLD_CHUNK: {row['id']}")
        result = {"record_type": "case_result", "id": row["id"]}
        for name, cond in conditions.items():
            top = [cid for cid, _ in cond["bm25"].search(row["input"], TOP_K)]
            covered = [projector.covers(cond["chunks"][cid]) for cid in top]
            measured = _measure(covered, gold, groups)
            measured["top_ids"] = top
            measured["top_chars"] = sum(len(cond["chunks"][cid]["text"]) for cid in top)
            result[name] = measured
        cases.append(result)

    metadata = {
        "record_type": "run_metadata", "probe_id": "CHUNK-02",
        "dataset_v2_sha256": sha256_utf8_lf(V2), "dataset_v3_sha256": sha256_utf8_lf(V3),
        "manifest_sha256": sha256_utf8_lf(MANIFEST), "official_chunks_sha256": sha256_utf8_lf(OFFICIAL),
        "conditions": {name: {"chunks_sha256": sha256_utf8_lf(c["path"]), "unique_chunks": len(c["chunks"])}
                       for name, c in conditions.items()},
        "k": TOP_K, "gram": GRAM, "threshold": THRESHOLD, "scope": "v2_relevant_25",
    }
    metrics = ("recall_at_5", "mrr_at_5", "group_recall_at_5", "group_mrr_at_5", "top_chars")
    summary = {"record_type": "summary", "cases": len(cases),
               **{name: {m: mean(case[name][m] for case in cases) for m in metrics}
                  for name in conditions}}
    with args.output.open("x", encoding="utf-8", newline="\n") as handle:
        for record in [metadata, *cases, summary]:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    print(json.dumps(summary, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
