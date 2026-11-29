"""서비스 기본 검색 경로(하이브리드 + 2단계 재정렬) 점수 게이트. 키·외부 호출 없이 돌아간다.

`hybrid_retrieve()`를 그대로 실행하되 외부 호출 두 곳만 녹화값으로 바꾼다.
- 질의 임베딩(`llm.embed`): D12에서 받아 둔 voyage-4 질의 벡터
- 재정렬(`llm.rerank`): D16(rerank-4-pro)·D25(rerank-5-fast)에서 받은 청크별 점수
BM25·문서군 필터·dense 순위(저장소의 voyage-4 벡터)·RRF·상위 5 선택·2단계 순서는 서비스 코드가 계산한다.
기준값은 D25 "A 2단계" v3 r2 판정 R@5 0.897·MRR 0.903이다. 다음 중 하나면 실패한다.
- 두 지표 평균 중 하나가 0.02 이상 하락
- 축소 경로(bm25_only·rerank_failed·reorder_failed)로 실행
- 녹화에 없는 후보가 재정렬에 들어옴: 후보 생성(BM25·필터·dense·RRF)이 바뀌어 녹화 점수로는 판정할 수 없다.
  의도한 변경이면 실제 호출로 다시 측정하고 녹화·기준값을 함께 갱신한다.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.rag import hybrid
from backend.services import llm
from backend.services.artifact_identity import sha256_utf8_lf
from evals.metrics_groups import group_mrr, group_recall_at_k

FIXTURE = ROOT / "evals" / "ci_service_gate_v3.jsonl"
QVEC = ROOT / "evals" / "ci_service_gate_v3_qvec.npy"
DEFAULT_BASELINE = ROOT / "evals" / "ci_baseline_v3_service.json"
DATASET = ROOT / "evals" / "dataset_v3.jsonl"
FROZEN = ROOT / "evals" / "FROZEN.json"
VECTOR_DIR = ROOT / "data" / "emb_api"
THRESHOLD = 0.02
GATED_METRICS = ("recall_at_5", "mrr")
UNSCORED = -1.0


def regression_drops(baseline: dict, current: dict, threshold: float = THRESHOLD) -> dict[str, float]:
    return {m: baseline[m] - current[m] for m in GATED_METRICS if baseline[m] - current[m] >= threshold - 1e-12}


def _check_inputs(baseline: dict) -> None:
    dataset_sha = sha256_utf8_lf(DATASET)
    if json.loads(FROZEN.read_text(encoding="utf-8"))["dataset_v3.jsonl"]["sha256"] != dataset_sha:
        raise ValueError("FROZEN_DATASET_HASH_MISMATCH")
    if baseline.get("dataset_sha256") != dataset_sha:
        raise ValueError("CI_BASELINE_DATASET_HASH_MISMATCH")
    if baseline.get("fixture_sha256") != sha256_utf8_lf(FIXTURE):
        raise ValueError("CI_SERVICE_FIXTURE_HASH_MISMATCH")
    if baseline.get("threshold_absolute_drop") != THRESHOLD:
        raise ValueError("CI_BASELINE_THRESHOLD_MISMATCH")


def evaluate(baseline_path: Path = DEFAULT_BASELINE) -> dict:
    import numpy as np

    baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
    _check_inputs(baseline)
    rows = [json.loads(line) for line in FIXTURE.read_text(encoding="utf-8").splitlines() if line.strip()]
    vectors = np.load(QVEC)
    if len(rows) != len(vectors):
        raise ValueError("CI_SERVICE_FIXTURE_VECTOR_COUNT")
    _, by_id = hybrid.load_index()
    current: dict = {}
    unscored: list[str] = []

    def embed(texts, *, model, **_kw):
        if model != hybrid.EMBED_MODEL or texts != [current["row"]["input"]]:
            raise ValueError("CI_SERVICE_UNEXPECTED_EMBED")
        return {"vectors": [vectors[current["index"]].tolist()], "cost_usd": 0.0}

    def rerank(query, documents, *, model, **_kw):
        table = {hybrid.COHERE_RERANK_MODEL: "stage1_scores", hybrid.COHERE_REORDER_MODEL: "stage2_scores"}.get(model)
        if table is None or query != current["row"]["input"]:
            raise ValueError("CI_SERVICE_UNEXPECTED_RERANK")
        recorded = {hybrid.rerank_document(by_id[c]): s for c, s in current["row"][table].items()}
        scores = []
        for doc in documents:
            if doc not in recorded:
                unscored.append(f"Q{current['row']['id']:03d}:{model}")
            scores.append(recorded.get(doc, UNSCORED))
        return {"scores": scores, "cost_usd": 0.0}

    saved = {name: getattr(llm, name) for name in ("embed", "rerank", "DEMO_MODE")}
    saved_dir = os.environ.get("DENSE_VECTOR_DIR")
    llm.embed, llm.rerank, llm.DEMO_MODE = embed, rerank, False
    os.environ["DENSE_VECTOR_DIR"] = str(VECTOR_DIR)
    per_case = []
    try:
        for index, row in enumerate(rows):
            current.update(row=row, index=index)
            result = hybrid.hybrid_retrieve(row["input"], question=row["input"], k=5)
            ranked = [hit["chunk_id"] for hit in result]
            groups = [set(g) for g in row["gold_groups"]]
            per_case.append({
                "id": row["id"], "degraded": result.degraded, "top5": ranked,
                "recall_at_5": group_recall_at_k(ranked, groups, 5), "mrr": group_mrr(ranked, groups),
            })
    finally:
        for name, value in saved.items():
            setattr(llm, name, value)
        if saved_dir is None:
            os.environ.pop("DENSE_VECTOR_DIR", None)
        else:
            os.environ["DENSE_VECTOR_DIR"] = saved_dir

    metrics = {m: sum(c[m] for c in per_case) / len(per_case) for m in GATED_METRICS}
    degraded = sorted({c["degraded"] for c in per_case if c["degraded"]})
    drops = regression_drops(baseline["metrics"], metrics)
    expected = {c["id"]: c for c in baseline["per_case"]}
    return {
        "status": "failed" if drops or degraded or unscored else "passed",
        "baseline_metrics": baseline["metrics"], "current_metrics": metrics,
        "regression_drops": drops, "degraded": degraded, "unscored_candidates": len(unscored),
        "per_case_deltas": [
            {"id": c["id"], **{m: c[m] - expected[c["id"]][m] for m in GATED_METRICS}} for c in per_case
        ],
        "per_case": per_case,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, default=DEFAULT_BASELINE)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    try:
        result = evaluate(args.baseline)
    except (OSError, UnicodeError, ValueError, KeyError, TypeError) as error:
        print(f"CI service gate could not run: {error}", file=sys.stderr)
        return 2
    print("Offline v3 r2 service path gate (hybrid + 2-stage rerank, recorded scores)")
    for m in GATED_METRICS:
        base, cur = result["baseline_metrics"][m], result["current_metrics"][m]
        print(f"{m}: baseline={base:.6f} current={cur:.6f} delta={cur - base:+.6f}")
    print(f"unscored_candidates={result['unscored_candidates']} degraded={result['degraded']}")
    for case in result["per_case_deltas"]:
        if any(case[m] < 0 for m in GATED_METRICS):
            print(f"  Q{case['id']:03d}: " + ", ".join(f"{m}={case[m]:+.6f}" for m in GATED_METRICS))
    print("FAIL" if result["status"] == "failed" else "PASS")
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 1 if result["status"] == "failed" else 0


if __name__ == "__main__":
    raise SystemExit(main())
