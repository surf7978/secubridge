"""서비스 기본 경로 CI 게이트의 녹화 파일을 기존 측정 기록에서 만든다(모델 호출 없음).

입력은 D25 "A 2단계" 측정(2026-11-14, v3 r2 R@5 0.897·MRR 0.903)에 쓰인 기록이다.
  --query-vectors  D12 질의 벡터(voyage-4, v3 관련 25문항)
  --stage1         D16 후보 전체와 rerank-4-pro 점수(pool_v3_E0_r1.json)
  --stage2         D25 상위 5와 rerank-5-fast 점수(top5_A_r1.json)
  --gold           v3 r2 판정 정답 묶음(dataset_v3.judged_r2.jsonl)
출력: evals/ci_service_gate_v3.jsonl, evals/ci_service_gate_v3_qvec.npy
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "evals" / "ci_service_gate_v3.jsonl"
QVEC = ROOT / "evals" / "ci_service_gate_v3_qvec.npy"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("query-vectors", "stage1", "stage2", "gold"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    args = parser.parse_args(argv)

    cases = [json.loads(line) for line in (ROOT / "evals/dataset_v3.jsonl").read_text(encoding="utf-8").splitlines()
             if line.strip()]
    cases = [c for c in cases if c["kind"] == "relevant"]
    vectors = json.loads(args.query_vectors.read_text(encoding="utf-8"))["queries"]
    stage1 = {r["id"]: r for r in json.loads(args.stage1.read_text(encoding="utf-8"))["rows"]}
    stage2 = {r["id"]: r for r in json.loads(args.stage2.read_text(encoding="utf-8"))["rows"]}
    gold = {}
    for line in args.gold.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        if row["kind"] == "relevant":
            gold[row["id"]] = [
                sorted({g["canonical"]} | {e["chunk_id"] for e in g["equivalents"] if e.get("status") == "accepted"})
                for g in row["gold_groups"]
            ]

    rows, qvec = [], []
    for case in cases:
        s1, s2 = stage1[case["id"]], stage2[case["id"]]
        if s1["failed"] or s2["failed"]:
            raise ValueError(f"FAILED_RECORD:Q{case['id']:03d}")
        rows.append({
            "id": case["id"], "input": case["input"], "gold_groups": gold[case["id"]],
            "stage1_scores": dict(zip(s1["pool"], s1["scores"])),
            "stage2_scores": dict(zip(s2["stage1"], s2["scores"])),
        })
        qvec.append(vectors[case["input"]])
    FIXTURE.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    np.save(QVEC, np.asarray(qvec, dtype="float32"))
    print(json.dumps({p.name: sha256(p) for p in (args.query_vectors, args.stage1, args.stage2, args.gold)},
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
