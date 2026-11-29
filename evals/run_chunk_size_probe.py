"""Compare existing chunks with a 400-character split using offline BM25."""
import argparse
import json
from pathlib import Path
from statistics import mean

from backend.rag.bm25 import BM25, load_chunks
from backend.services.artifact_identity import sha256_utf8_lf
from evals.metrics import mrr, recall_at_k


ROOT = Path(__file__).resolve().parents[1]
DATASET = ROOT / "evals/dataset_v2.jsonl"
CHUNKS = ROOT / "data/chunks.jsonl"
MANIFEST = ROOT / "data/manifest.jsonl"
CHUNK_SIZE = 400
TOP_K = 5


def _split_chunks(chunks: list[dict]) -> tuple[list[dict], dict[str, str]]:
    parts = []
    parents = {}
    for chunk in chunks:
        text = chunk["text"]
        for start in range(0, len(text), CHUNK_SIZE):
            fragment = text[start:start + CHUNK_SIZE]
            if fragment.strip():
                part_id = f"{chunk['chunk_id']}:{start}"
                parts.append({"chunk_id": part_id, "text": fragment})
                parents[part_id] = chunk["chunk_id"]
    return parts, parents


def _measure(ranked: list[str], gold: set[str]) -> dict:
    return {"ranked": ranked, "recall_at_5": recall_at_k(ranked, gold, TOP_K),
            "mrr_at_5": mrr(ranked, gold)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    output = parser.parse_args().output
    frozen = json.loads(DATASET.with_name("FROZEN.json").read_text(encoding="utf-8"))[DATASET.name]
    dataset_sha = sha256_utf8_lf(DATASET)
    manifest_sha = sha256_utf8_lf(MANIFEST)
    rows = [json.loads(line) for line in DATASET.read_text(encoding="utf-8").splitlines()]
    relevant = [row for row in rows if row["kind"] == "relevant"]
    if (dataset_sha != frozen["sha256"] or len(rows) != frozen["count"]
            or len(relevant) != frozen["relevant"]
            or {row["corpus_version"] for row in rows} != {manifest_sha[:12]}):
        raise ValueError("FROZEN_DATASET_OR_CORPUS_MISMATCH")

    chunks = load_chunks(CHUNKS)
    parts, parents = _split_chunks(chunks)
    baseline = BM25(chunks)
    candidate = BM25(parts)
    baseline_ids = set(baseline.ids)
    cases = []
    for row in relevant:
        gold = set(row["gold_chunks"])
        if not gold or not gold.issubset(baseline_ids):
            raise ValueError(f"UNKNOWN_GOLD_CHUNK: {row['id']}")
        original = [chunk_id for chunk_id, _ in baseline.search(row["input"], TOP_K)]
        ranked_parts = candidate.search(row["input"], candidate.n)
        projected = list(dict.fromkeys(parents[part_id] for part_id, _ in ranked_parts))[:TOP_K]
        cases.append({"record_type": "case_result", "id": row["id"],
                      "baseline": _measure(original, gold), "split_400": _measure(projected, gold)})

    metadata = {
        "record_type": "run_metadata", "probe_id": "CHUNK-01", "dataset_sha256": dataset_sha,
        "manifest_sha256": manifest_sha, "chunks_sha256": sha256_utf8_lf(CHUNKS),
        "baseline_chunks": len(chunks), "split_chunks": len(parts), "chunk_size": CHUNK_SIZE,
        "parent_id_projection": True, "k": TOP_K, "scope": "relevant_only",
    }
    summary = {
        "record_type": "summary", "cases": len(cases),
        **{condition: {metric: mean(case[condition][metric] for case in cases)
                       for metric in ("recall_at_5", "mrr_at_5")}
           for condition in ("baseline", "split_400")},
    }
    with output.open("x", encoding="utf-8", newline="\n") as handle:
        for record in [metadata, *cases, summary]:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
