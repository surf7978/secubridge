"""Fast offline score regression gate for the canonical v2 BM25 service retriever."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.rag.retrieve import retrieve
from backend.services.artifact_identity import sha256_utf8_lf
from evals.metrics import mrr, recall_at_k

DATASET = ROOT / "evals" / "dataset_v2.jsonl"
FROZEN = ROOT / "evals" / "FROZEN.json"
MANIFEST = ROOT / "data" / "manifest.jsonl"
DEFAULT_BASELINE = ROOT / "evals" / "ci_baseline_v2_bm25.json"
SAMPLE_IDS = (1, 3, 5, 8, 10, 32, 36, 39)
THRESHOLD = 0.02
GATED_METRICS = ("recall_at_5", "mrr")


def regression_drops(baseline: dict, current: dict, threshold: float = THRESHOLD) -> dict[str, float]:
    """Return metrics whose absolute mean score drop meets the configured limit."""
    return {
        metric: baseline[metric] - current[metric]
        for metric in GATED_METRICS
        if baseline[metric] - current[metric] >= threshold - 1e-12
    }


def evaluate(baseline_path: Path = DEFAULT_BASELINE) -> dict:
    baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
    dataset_sha = sha256_utf8_lf(DATASET)
    manifest_sha = sha256_utf8_lf(MANIFEST)
    frozen = json.loads(FROZEN.read_text(encoding="utf-8"))
    if frozen.get(DATASET.name, {}).get("sha256") != dataset_sha:
        raise ValueError("FROZEN_DATASET_HASH_MISMATCH")
    if baseline.get("dataset_sha256") != dataset_sha:
        raise ValueError("CI_BASELINE_DATASET_HASH_MISMATCH")
    if baseline.get("corpus_manifest_sha256") != manifest_sha:
        raise ValueError("CI_BASELINE_CORPUS_HASH_MISMATCH")
    if tuple(baseline.get("sample_ids", ())) != SAMPLE_IDS:
        raise ValueError("CI_BASELINE_SAMPLE_MISMATCH")
    if baseline.get("threshold_absolute_drop") != THRESHOLD:
        raise ValueError("CI_BASELINE_THRESHOLD_MISMATCH")

    rows = {
        row["id"]: row
        for line in DATASET.read_text(encoding="utf-8").splitlines()
        if line.strip()
        for row in [json.loads(line)]
    }
    per_case = []
    for case_id in SAMPLE_IDS:
        row = rows.get(case_id)
        if not row or row.get("kind") != "relevant" or not row.get("gold_chunks"):
            raise ValueError(f"CI_SAMPLE_INVALID:Q{case_id:03d}")
        ranked = [hit["chunk_id"] for hit in retrieve(row["input"], k=10)]
        gold = set(row["gold_chunks"])
        per_case.append({
            "id": case_id,
            "recall_at_5": recall_at_k(ranked, gold, 5),
            "mrr": mrr(ranked, gold),
        })

    current = {
        metric: sum(case[metric] for case in per_case) / len(per_case)
        for metric in GATED_METRICS
    }
    baseline_metrics = baseline["metrics"]
    drops = regression_drops(baseline_metrics, current)
    expected_cases = {row["id"]: row for row in baseline.get("per_case", [])}
    case_deltas = [
        {
            "id": case["id"],
            **{
                metric: case[metric] - expected_cases[case["id"]][metric]
                for metric in GATED_METRICS
            },
        }
        for case in per_case
    ]
    return {
        "status": "failed" if drops else "passed",
        "dataset_sha256": dataset_sha,
        "corpus_manifest_sha256": manifest_sha,
        "sample_ids": [f"Q{case_id:03d}" for case_id in SAMPLE_IDS],
        "threshold_absolute_drop": THRESHOLD,
        "baseline_metrics": baseline_metrics,
        "current_metrics": current,
        "regression_drops": drops,
        "per_case_deltas": case_deltas,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, default=DEFAULT_BASELINE)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    try:
        result = evaluate(args.baseline)
    except (OSError, UnicodeError, ValueError, KeyError, TypeError) as error:
        print(f"CI evaluation gate could not run: {error}", file=sys.stderr)
        return 2

    print("Offline v2 BM25 score gate")
    for metric in GATED_METRICS:
        base = result["baseline_metrics"][metric]
        current = result["current_metrics"][metric]
        delta = current - base
        print(f"{metric}: baseline={base:.6f} current={current:.6f} delta={delta:+.6f}")
    if result["regression_drops"]:
        print("Regression cases:")
        for case in result["per_case_deltas"]:
            if any(case[metric] < 0 for metric in GATED_METRICS):
                print(f"  Q{case['id']:03d}: " + ", ".join(
                    f"{metric}={case[metric]:+.6f}" for metric in GATED_METRICS
                ))
        print("FAIL: at least one gated mean score dropped by 0.02 or more")
    else:
        print("PASS: neither gated mean score dropped by 0.02")

    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 1 if result["regression_drops"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
