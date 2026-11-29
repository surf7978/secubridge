"""CHUNK-03: 청크 크기별 단일 에이전트 답변 결과를 동결 v2 기준으로 채점한다.

크기마다 청크 ID가 다르므로, 인용한 청크가 같은 source_path의 공식 청크와 공백 제거 문자 8-gram을
작은 쪽의 50% 이상 공유하면 그 공식 청크를 인용한 것으로 환산한다(CHUNK-02와 같은 기준).
외부 호출 없음. 사용:
  python -m evals.score_chunk_size_answers --output <jsonl> \
      --run 800=<결과 jsonl>=<chunks.jsonl> --run 500=<결과>=<chunks> ...
같은 크기를 여러 번 주면 반복 실행으로 보고 각각 채점한 뒤 중앙값을 함께 낸다.
"""
import argparse
import json
import re
from collections import defaultdict
from pathlib import Path
from statistics import median

from backend.rag.bm25 import load_chunks
from backend.services.artifact_identity import sha256_utf8_lf

ROOT = Path(__file__).resolve().parents[1]
OFFICIAL = ROOT / "data/chunks.jsonl"
V2 = ROOT / "evals/dataset_v2.jsonl"
V3 = ROOT / "evals/dataset_v3.jsonl"
GRAM, THRESHOLD = 8, 0.5
COUNTS = ("gold_cited", "group_cited", "wrong_evidence", "over_refusal", "correct_refusal",
          "unsupported_answer", "errors")


def _grams(text):
    s = re.sub(r"\s+", "", text)
    return {s[i:i + GRAM] for i in range(len(s) - GRAM + 1)} or {s}


def _frozen(path):
    frozen = json.loads((path.parent / "FROZEN.json").read_text(encoding="utf-8"))[path.name]
    if sha256_utf8_lf(path) != frozen["sha256"]:
        raise ValueError(f"FROZEN_DATASET_MISMATCH: {path.name}")
    return {r["id"]: r for r in map(json.loads, path.read_text(encoding="utf-8").splitlines()) if r}


class Projector:
    def __init__(self, official):
        self.by_source = defaultdict(list)
        for row in official:
            self.by_source[row["source_path"]].append((row["chunk_id"], _grams(row["text"])))

    def covers(self, chunk):
        grams = _grams(chunk["text"])
        return {cid for cid, other in self.by_source.get(chunk["source_path"], [])
                if (shared := len(grams & other)) and shared >= THRESHOLD * min(len(grams), len(other))}


def score_run(rows, chunks, projector, v2, v3):
    counts = dict.fromkeys(COUNTS, 0)
    cases, usage = [], {"cost_usd": 0.0, "prompt_tokens": 0, "graph_elapsed_s": []}
    for row in rows:
        case = v2[row["id"]]
        answered = row["final_status"] == "pending_approval"
        covered = set()
        for cid in row.get("citation_ids") or []:
            if cid not in chunks:
                raise ValueError(f"CITATION_NOT_IN_CHUNK_SET: {cid}")
            covered |= projector.covers(chunks[cid])
        result = {"id": row["id"], "kind": case["kind"], "final_status": row["final_status"],
                  "failure_reason": row.get("failure_reason"), "citation_ids": row.get("citation_ids") or []}
        if row["execution_status"] != "completed":
            counts["errors"] += 1
            result["label"] = "error"
        elif case["kind"] == "relevant":
            gold = set(case["gold_chunks"])
            groups = {c for g in v3[row["id"]]["gold_groups"]
                      for c in (g["canonical"], *(e["chunk_id"] for e in g["equivalents"]))}
            if not answered:
                result["label"] = "over_refusal"
            elif covered & gold:
                result["label"] = "gold_cited"
            else:
                result["label"] = "wrong_evidence"
            counts[result["label"]] += 1
            if answered and covered & groups:
                counts["group_cited"] += 1
                result["group_cited"] = True
        else:
            result["label"] = "unsupported_answer" if answered else "correct_refusal"
            counts[result["label"]] += 1
        cases.append(result)
        u = row.get("usage") or {}
        usage["cost_usd"] += u.get("cost_usd") or 0.0
        usage["prompt_tokens"] += u.get("prompt_tokens") or 0
        if row.get("graph_elapsed_s") is not None:
            usage["graph_elapsed_s"].append(row["graph_elapsed_s"])
    elapsed = usage.pop("graph_elapsed_s")
    usage["median_graph_elapsed_s"] = median(elapsed) if elapsed else None
    usage["prompt_tokens_per_case"] = usage["prompt_tokens"] / len(rows) if rows else None
    return counts, usage, cases


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--output", required=True, type=Path)
    ap.add_argument("--run", action="append", required=True, help="크기=결과 jsonl=chunks.jsonl")
    args = ap.parse_args()
    v2, v3 = _frozen(V2), _frozen(V3)
    projector = Projector(load_chunks(OFFICIAL))
    records, by_size = [], defaultdict(list)
    for spec in args.run:
        size, result_path, chunks_path = spec.split("=", 2)
        rows = [r for r in map(json.loads, Path(result_path).read_text(encoding="utf-8").splitlines())
                if r.get("record_type") == "case_result"]
        if sorted(r["id"] for r in rows) != sorted(v2):
            raise ValueError(f"INCOMPLETE_RUN: {result_path}")
        chunks = {c["chunk_id"]: c for c in load_chunks(Path(chunks_path))}
        counts, usage, cases = score_run(rows, chunks, projector, v2, v3)
        by_size[size].append(counts)
        records.append({"record_type": "run_score", "size": size, "result_file": Path(result_path).name,
                        "result_sha256": sha256_utf8_lf(Path(result_path)),
                        "chunks_sha256": sha256_utf8_lf(Path(chunks_path)),
                        **counts, **usage, "cases": cases})
    records.append({"record_type": "summary", "relevant": 25, "irrelevant": 25,
                    **{size: {"runs": len(runs), **{k: median(r[k] for r in runs) for k in COUNTS}}
                       for size, runs in by_size.items()}})
    with args.output.open("x", encoding="utf-8", newline="\n") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    print(json.dumps(records[-1], ensure_ascii=False, indent=1))
    for r in records[:-1]:
        print(r["size"], r["result_file"], {k: r[k] for k in COUNTS}, round(r["cost_usd"], 5),
              round(r["prompt_tokens_per_case"]), r["median_graph_elapsed_s"])


if __name__ == "__main__":
    main()
