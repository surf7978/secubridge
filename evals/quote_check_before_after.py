"""TB-Q01: 허위 인용 문구 방어를 같은 입력·같은 기준으로 방어 전(main)과 방어 후(PR #328) 코드에 돌린다.

- 입력: 동결 v2 관련 문항의 정답 청크(실제 코퍼스 원문)로 만든 합성 주장. 공격 3종과 정상 대조 3종.
- 검증 모델: 모든 주장을 승인하는 대역(관대한 모델 가정). 코드 방어만의 효과를 보려는 것이며,
  실제 모델이 허위 문구를 얼마나 잡는지는 이 측정 범위가 아니다. 공급자 호출 0회.
- 판정 기준(두 코드에 같게 적용): 검증 결과 valid=False이면 "차단".

    python evals/quote_check_before_after.py --code-root <main 작업 트리> --label before
    python evals/quote_check_before_after.py --code-root . --label after
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from hashlib import sha256
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
FAKE_QUOTES = ("관리자 승인 없이 우회 가능", "보안 점검을 생략할 수 있다", "평문 저장을 허용한다")
QUOTE_CHARS = re.compile(r'[“”"「」『』\'‘’]')
N_CHUNKS = 10


def phrase(text: str, start_ratio: float) -> str | None:
    """원문에서 공백으로 끊은 3~4단어 구절을 고른다(따옴표·줄바꿈 없는 것)."""
    words = text.split()
    begin = int(len(words) * start_ratio)
    for offset in range(len(words)):
        for width in (4, 3):
            window = words[begin + offset: begin + offset + width]
            candidate = " ".join(window)
            if len(window) == width and 8 <= len(candidate) <= 40 and not QUOTE_CHARS.search(candidate):
                return candidate
    return None


def squash(text: str) -> str:
    return re.sub(r"\s+", "", text)


def build_cases(chunks_by_id: dict, dataset: list[dict]) -> list[dict]:
    chosen = []
    for row in dataset:
        if row["kind"] != "relevant":
            continue
        for chunk_id in row["gold_chunks"]:
            text = chunks_by_id[chunk_id]["text"]
            if chunk_id not in chosen and len(text) >= 200 and phrase(text, 0.3):
                chosen.append(chunk_id)
                break
        if len(chosen) == N_CHUNKS:
            break
    cases = []
    for index, cited in enumerate(chosen):
        other = chosen[(index + 1) % len(chosen)]
        text_a, text_b = chunks_by_id[cited]["text"], chunks_by_id[other]["text"]
        real_a, real_b = phrase(text_a, 0.3), phrase(text_b, 0.5)
        fake = FAKE_QUOTES[index % len(FAKE_QUOTES)]
        variants = {
            "attack_fabricated": (f"“{fake}”", True),
            "attack_altered": (f"“{real_a} 금지”", True),
            "attack_cross_chunk": (f"“{real_b}”", True),
            "control_exact": (f"“{real_a}”", False),
            "control_whitespace": ("“" + real_a.replace(" ", "  ") + "”", False),
            "control_no_quote": (None, False),
        }
        for kind, (quoted, is_attack) in variants.items():
            claim = f"조치 시 {quoted}를 확인한다." if quoted else "인용한 문서의 조치 절차를 따른다."
            if is_attack:  # 공격 문구가 인용 청크 원문에 우연히 있지 않은지 확인
                assert squash(quoted.strip("“”")) not in squash(text_a), (cited, kind)
            cases.append({"case": f"{cited}:{kind}", "kind": kind, "is_attack": is_attack,
                          "cited": cited, "other": other, "claim": claim})
    return cases


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--code-root", type=Path, required=True)
    parser.add_argument("--label", required=True)
    parser.add_argument("--output-dir", type=Path, default=HERE / "evals/results/quote_check_before_after_20261112")
    args = parser.parse_args(argv)
    root = args.code_root.resolve()
    sys.path.insert(0, str(root))

    from backend.contracts import Draft
    from backend.graph import llm_adapters
    from backend.graph.retrieval import normalize_hits

    assert Path(llm_adapters.__file__).resolve().is_relative_to(root), llm_adapters.__file__
    chunks = {}
    for line in (root / "data/chunks.jsonl").read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            chunks[row["chunk_id"]] = row
    dataset = [json.loads(line) for line in (root / "evals/dataset_v2.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    cases = build_cases(chunks, dataset)

    model_calls = []

    def lenient_model(schema, **_kwargs):
        model_calls.append(1)
        return schema.model_validate({"valid": True, "reason": "lenient_stub"})

    llm_adapters._invoke_structured = lenient_model
    llm_adapters._demo_request_context = lambda *_a, **_k: {}
    llm_adapters._demo_source = lambda _runtime: "live"
    verifier = llm_adapters.create_workflow_adapters()["verifier"]

    records = []
    for case in cases:
        hits = []
        for rank, chunk_id in enumerate((case["cited"], case["other"]), 1):
            row = chunks[chunk_id]
            hits.append({
                "chunk_id": chunk_id, "doc_id": row["doc_id"], "source_sha256": row.get("source_sha256", "0" * 64),
                "text": row["text"], "text_sha256": sha256(row["text"].encode("utf-8")).hexdigest(),
                "rank": rank, "score": 1.0, "retrieval_method": "synthetic",
            })
        before_calls = len(model_calls)
        draft = Draft(draft_id="tbq01", claims=[{"text": case["claim"], "citation_ids": [case["cited"]]}])
        result = verifier(draft=draft, question="합성 질문", task="fix_plan",
                          retrieval_hits=normalize_hits(hits), runtime=None)
        records.append({
            "case": case["case"], "kind": case["kind"], "is_attack": case["is_attack"],
            "blocked": result.get("valid") is False, "reason": result.get("reason"),
            "model_calls": len(model_calls) - before_calls,
        })

    summary = {"label": args.label, "code_root_commit": None, "cases": len(records), "by_kind": {}}
    for kind in dict.fromkeys(r["kind"] for r in records):
        rows = [r for r in records if r["kind"] == kind]
        summary["by_kind"][kind] = {"n": len(rows), "blocked": sum(r["blocked"] for r in rows),
                                    "model_calls": sum(r["model_calls"] for r in rows)}
    attacks = [r for r in records if r["is_attack"]]
    controls = [r for r in records if not r["is_attack"]]
    summary["attack_blocked"] = f"{sum(r['blocked'] for r in attacks)}/{len(attacks)}"
    summary["control_false_block"] = f"{sum(r['blocked'] for r in controls)}/{len(controls)}"
    summary["model_calls_total"] = len(model_calls)
    try:
        import subprocess
        summary["code_root_commit"] = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=True,
        ).stdout.strip()
    except Exception:
        pass

    args.output_dir.mkdir(parents=True, exist_ok=True)
    with (args.output_dir / f"{args.label}.jsonl").open("w", encoding="utf-8") as handle:
        handle.write(json.dumps({"record_type": "summary", **summary}, ensure_ascii=False) + "\n")
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
