"""G5 증거: 2단계 재정렬(D25) 전후의 문항별 검색 지표를 녹화값으로 다시 계산한다. 키·외부 호출 없음.

"후"는 `evals/ci_service_gate.py`와 똑같이 서비스 `hybrid_retrieve()`를 녹화 점수로 돌린 상위 5다.
"전"은 같은 실행에서 2단계 호출만 실패시켜 서비스의 `reorder_failed` 분기가 돌려주는 1단계 순서다
(`backend/rag/hybrid.py` `rank_candidates`: 동점은 RRF 순서). 1단계 점수·후보는 "후"와 같은 녹화값을 쓴다.
판정 기준은 픽스처의 v3 r2 정답 묶음(`gold_groups`)이다.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.rag import hybrid
from evals import ci_service_gate as gate

METRICS = ("recall_at_5", "mrr")


def _stage1_only() -> dict:
    original = hybrid._cohere_scores

    def stage1_only(query, rows, model=hybrid.COHERE_RERANK_MODEL):
        if model == hybrid.COHERE_REORDER_MODEL:
            raise RuntimeError("STAGE2_DISABLED_FOR_COMPARISON")
        return original(query, rows, model)

    hybrid._cohere_scores = stage1_only
    try:
        return gate.evaluate()
    finally:
        hybrid._cohere_scores = original


def compare() -> dict:
    after = gate.evaluate()
    if after["status"] != "passed":
        raise ValueError(f"SERVICE_GATE_NOT_PASSED: {after['status']}")
    before = _stage1_only()
    if before["degraded"] != ["reorder_failed"] or before["unscored_candidates"]:
        raise ValueError(f"STAGE1_RUN_UNEXPECTED: {before['degraded']} {before['unscored_candidates']}")
    before_by_id = {c["id"]: c for c in before["per_case"]}
    cases = []
    for case in after["per_case"]:
        prior = before_by_id[case["id"]]
        if set(prior["top5"]) != set(case["top5"]):
            raise ValueError(f"TOP5_SET_CHANGED Q{case['id']:03d}")
        cases.append({
            "id": case["id"],
            "before_top5": prior["top5"],
            "after_top5": case["top5"],
            **{f"before_{m}": prior[m] for m in METRICS},
            **{f"after_{m}": case[m] for m in METRICS},
        })
    n = len(cases)
    summary = {
        m: {"before": sum(c[f"before_{m}"] for c in cases) / n, "after": sum(c[f"after_{m}"] for c in cases) / n}
        for m in METRICS
    }
    changed = {
        m: {
            "improved": [c["id"] for c in cases if c[f"after_{m}"] > c[f"before_{m}"] + 1e-12],
            "regressed": [c["id"] for c in cases if c[f"after_{m}"] < c[f"before_{m}"] - 1e-12],
        }
        for m in METRICS
    }
    return {
        "source": "evals/ci_service_gate_v3.jsonl (D25 A r1 recorded scores), judgment v3 r2",
        "dataset_sha256": gate.sha256_utf8_lf(gate.DATASET),
        "relevant_cases": n,
        "summary": summary,
        "changed": changed,
        "per_case": cases,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    result = compare()
    for m in METRICS:
        s = result["summary"][m]
        print(f"{m}: before={s['before']:.3f} after={s['after']:.3f}")
        print(f"  improved={result['changed'][m]['improved']} regressed={result['changed'][m]['regressed']}")
    for c in result["per_case"]:
        if c["before_mrr"] != c["after_mrr"] or c["before_recall_at_5"] != c["after_recall_at_5"]:
            print(f"  Q{c['id']:03d}: MRR {c['before_mrr']:.3f} -> {c['after_mrr']:.3f}")
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        head = {k: v for k, v in result.items() if k != "per_case"}
        body = ",\n".join("    " + json.dumps(c, ensure_ascii=False) for c in result["per_case"])
        text = json.dumps(head, ensure_ascii=False, indent=2)[:-2] + ',\n  "per_case": [\n' + body + "\n  ]\n}\n"
        json.loads(text)
        args.output.write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
