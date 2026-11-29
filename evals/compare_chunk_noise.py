"""재현 가능한 정리 전후 서비스 BM25 비교(동결 v2 관련 25건, 로컬 전용)."""
from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
import uuid

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.rag.bm25 import BM25, load_chunks
from evals.metrics import mrr, recall_at_k

BEFORE = "c63ba8a44016776b7830b8a7380c6367163d63b2"
AFTER = "d9ca967c1fe9108e80a1f29c4b6547093ce45f26"
DATASET = "evals/dataset_v2.jsonl"
BASELINE = "evals/results/service_bm25_v2_c63ba8a.jsonl"
FROZEN_DATASET_SHA = "d7f889cca2ad68da6e5f5f824dcd45d1c69eb69356248c7e5ac21b4549b34ede"
BEFORE_CHUNKS_SHA = "cc94aa155218fa5ed0143db87f3be5ec745527352a1bec12fd70d7dab4ebd9a1"
AFTER_CHUNKS_SHA = "07fd4a57bd8693d00f9b02094687bca582a2691d6b0394b749e283a6bfc7229a"
MANIFEST_SHA = "5b9c2ea91d97ad9f1b3a552bf46fd94fb32f097e2cff244aa29adf1ff58ec7e8"


def git_is_dirty() -> bool:
    status = subprocess.run(
        ["git", "status", "--porcelain"], cwd=ROOT, check=True,
        capture_output=True, text=True, encoding="utf-8",
    )
    return bool(status.stdout.strip())


def resolve_output_path(requested: Path | None) -> Path:
    if requested is not None:
        path = requested.expanduser()
        return path if path.is_absolute() else ROOT / path
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_id = uuid.uuid4().hex[:8]
    return ROOT / "evals/results/rag_chunk_noise_compare_runs" / f"{stamp}_{run_id}.jsonl"


def open_output(path: Path, *, overwrite: bool = False):
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = "w" if overwrite else "x"
    try:
        return path.open(mode, encoding="utf-8", newline="\n")
    except FileExistsError as exc:
        raise FileExistsError(f"{path} already exists; use --overwrite with --output to replace it") from exc


def git_blob(revision: str, path: str) -> bytes:
    return subprocess.run(
        ["git", "show", f"{revision}:{path}"], cwd=ROOT,
        check=True, capture_output=True,
    ).stdout


def parse_rows(data: bytes) -> list[dict]:
    return [json.loads(line) for line in data.decode("utf-8").splitlines() if line.strip()]


def score_version(chunks: list[dict], cases: list[dict]) -> list[dict]:
    unique = [row for row in chunks if row.get("duplicate_of") is None]
    searcher = BM25(unique)
    output = []
    for case in cases:
        top = searcher.search(case["input"], 5)
        ranked = [chunk_id for chunk_id, _ in top]
        gold = set(case["gold_chunks"])
        output.append({
            "id": case["id"],
            "gold_chunk_ids": case["gold_chunks"],
            "top5": [{"chunk_id": chunk_id, "score": score} for chunk_id, score in top],
            "recall_at_5": recall_at_k(ranked, gold, 5),
            "first_gold_rank": next(
                (rank for rank, chunk_id in enumerate(ranked, 1) if chunk_id in gold),
                None,
            ),
            "reciprocal_rank_at_5": mrr(ranked, gold),
        })
    return output


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Reproduce the pinned chunk-noise BM25 comparison.")
    parser.add_argument("--output", type=Path, help="Write JSONL to this path (relative paths use the repository root).")
    parser.add_argument("--overwrite", action="store_true", help="Replace an existing file selected with --output.")
    args = parser.parse_args(argv)
    if args.overwrite and args.output is None:
        parser.error("--overwrite requires --output")
    output_path = resolve_output_path(args.output)
    dirty_at_run = git_is_dirty()
    if output_path.exists() and not args.overwrite:
        parser.error(f"{output_path} already exists; use --overwrite with --output to replace it")

    before_bytes = git_blob(BEFORE, "data/chunks.jsonl")
    after_bytes = git_blob(AFTER, "data/chunks.jsonl")
    assert hashlib.sha256(before_bytes).hexdigest() == BEFORE_CHUNKS_SHA
    assert hashlib.sha256(after_bytes).hexdigest() == AFTER_CHUNKS_SHA

    before_manifest = git_blob(BEFORE, "data/manifest.jsonl")
    after_manifest = git_blob(AFTER, "data/manifest.jsonl")
    assert hashlib.sha256(before_manifest).hexdigest() == MANIFEST_SHA
    assert before_manifest == after_manifest

    dataset_bytes = git_blob(AFTER, DATASET)
    assert hashlib.sha256(dataset_bytes).hexdigest() == FROZEN_DATASET_SHA
    assert git_blob(BEFORE, DATASET) == dataset_bytes
    dataset = parse_rows(dataset_bytes)
    frozen = json.loads(git_blob(AFTER, "evals/FROZEN.json"))
    assert frozen["dataset_v2.jsonl"]["sha256"] == FROZEN_DATASET_SHA
    assert frozen["dataset_v2.jsonl"]["count"] == 50
    assert {row["corpus_version"] for row in dataset} == {MANIFEST_SHA[:12]}

    for path in ("backend/rag/bm25.py", "backend/rag/retrieve.py"):
        assert git_blob(BEFORE, path) == git_blob(AFTER, path), f"검색 코드 변경: {path}"

    before_all = parse_rows(before_bytes)
    after_all = parse_rows(after_bytes)
    before_ids = [row["chunk_id"] for row in before_all]
    after_ids = [row["chunk_id"] for row in after_all]
    assert before_ids == after_ids, "정리 전후 chunk_id·행 순서가 바뀜"
    changed = [
        {"chunk_id": old["chunk_id"], "doc_id": old["doc_id"],
         "source_path": old.get("source_path"), "page_spans_before": old.get("page_spans"),
         "page_spans_after": new.get("page_spans"),
         "chars_before": old.get("chars"), "chars_after": new.get("chars"),
         "text_before": old["text"], "text_after": new["text"]}
        for old, new in zip(before_all, after_all)
        if old["text"] != new["text"]
    ]
    for old, new in zip(before_all, after_all):
        if old["text"] != new["text"]:
            for key in old:
                if key not in {"text", "chars", "chunk_sha256", "page_spans"}:
                    assert old[key] == new.get(key), f"비대상 필드 변경: {old['chunk_id']} {key}"

    cases = [row for row in dataset if row["kind"] == "relevant"]
    assert len(cases) == 25
    before = score_version(before_all, cases)
    after = score_version(after_all, cases)

    baseline_rows = [
        json.loads(line) for line in (ROOT / BASELINE).read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    saved = {row["id"]: row["ranked_ids"] for row in baseline_rows
             if row.get("record_type") == "case_result"}
    assert len(saved) == 25
    for result in before:
        assert [item["chunk_id"] for item in result["top5"]] == saved[result["id"]], (
            f"정리 전 상위 5개가 저장된 기준 결과와 다름: #{result['id']}"
        )

    changed_by_id = {row["chunk_id"]: row for row in changed}
    case_results = []
    for old, new in zip(before, after):
        old_ids = [item["chunk_id"] for item in old["top5"]]
        new_ids = [item["chunk_id"] for item in new["top5"]]
        visible_changed = [
            changed_by_id[cid] for cid in dict.fromkeys(old_ids + new_ids)
            if cid in changed_by_id
        ]
        case_results.append({
            "record_type": "case_result",
            "id": old["id"],
            "gold_chunk_ids": old["gold_chunk_ids"],
            "before": old,
            "after": new,
            "top5_order_changed": old_ids != new_ids,
            "changed_text_in_before_or_after_top5": [
                item["chunk_id"] for item in visible_changed
            ],
            "changed_gold_chunks": [
                cid for cid in old["gold_chunk_ids"] if cid in changed_by_id
            ],
        })

    before_recall = sum(row["recall_at_5"] for row in before) / len(before)
    after_recall = sum(row["recall_at_5"] for row in after) / len(after)
    before_mrr = sum(row["reciprocal_rank_at_5"] for row in before) / len(before)
    after_mrr = sum(row["reciprocal_rank_at_5"] for row in after) / len(after)
    summary = {
        "record_type": "run_metadata",
        "measured_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "comparison_type": "retrospective_reproduction",
        "code_commit": AFTER,
        "comparison_script": "evals/compare_chunk_noise.py",
        "comparison_script_sha256": hashlib.sha256(
            Path(__file__).read_text(encoding="utf-8").replace("\r\n", "\n").encode("utf-8")
        ).hexdigest(),
        "git_dirty_at_run": dirty_at_run,
        "before_commit": BEFORE,
        "after_commit": AFTER,
        "dataset": DATASET,
        "dataset_sha256": FROZEN_DATASET_SHA,
        "manifest_sha256": MANIFEST_SHA,
        "before_chunks_sha256": BEFORE_CHUNKS_SHA,
        "after_chunks_sha256": AFTER_CHUNKS_SHA,
        "before_total_rows": len(before_all),
        "after_total_rows": len(after_all),
        "before_unique_chunks": sum(row.get("duplicate_of") is None for row in before_all),
        "after_unique_chunks": sum(row.get("duplicate_of") is None for row in after_all),
        "text_changed_chunks": len(changed),
        "relevant_cases": len(cases),
        "retriever": "backend.rag.retrieve.retrieve / backend.rag.bm25.BM25",
        "parameters": {"ngram_n": 2, "k1": 1.5, "b": 0.75, "k": 5},
        "metrics": {
            "before_recall_at_5": before_recall,
            "after_recall_at_5": after_recall,
            "delta_recall_at_5": after_recall - before_recall,
            "before_mrr_at_5": before_mrr,
            "after_mrr_at_5": after_mrr,
            "delta_mrr_at_5": after_mrr - before_mrr,
            "cases_with_top5_order_change": sum(row["top5_order_changed"] for row in case_results),
            "cases_with_gold_rank_change": sum(
                row["before"]["first_gold_rank"] != row["after"]["first_gold_rank"]
                for row in case_results
            ),
            "cases_with_changed_text_chunk_in_top5": sum(
                bool(row["changed_text_in_before_or_after_top5"]) for row in case_results
            ),
            "changed_gold_chunk_count": len({
                cid for row in case_results for cid in row["changed_gold_chunks"]
            }),
            "no_gold_in_top5_before": [row["id"] for row in before
                                       if row["first_gold_rank"] is None],
            "no_gold_in_top5_after": [row["id"] for row in after
                                      if row["first_gold_rank"] is None],
        },
        "limitations": [
            "관련 25문항의 BM25 상위 5개 검색만 비교했다.",
            "dense, RRF, reranker, 답변 품질은 평가하지 않았다.",
            "정리 후 MRR 요약값은 피드백에서 먼저 공개되어 블라인드 실험이 아니다.",
        ],
    }

    with open_output(output_path, overwrite=args.overwrite) as handle:
        handle.write(json.dumps(summary, ensure_ascii=False) + "\n")
        for row in case_results:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
        change_ledger = []
        for item in changed:
            before_text = item.pop("text_before")
            after_text = item.pop("text_after")
            change_ledger.append({
                **item,
                "text_sha256_before": hashlib.sha256(before_text.encode("utf-8")).hexdigest(),
                "text_sha256_after": hashlib.sha256(after_text.encode("utf-8")).hexdigest(),
                "unified_diff": "\n".join(difflib.unified_diff(
                    before_text.splitlines(), after_text.splitlines(),
                    fromfile="before", tofile="after", lineterm="",
                )),
            })
        handle.write(json.dumps({
            "record_type": "changed_chunk_ledger",
            "items": change_ledger,
            "note": "Full texts remain available at pinned before/after commits; this ledger stores exact changed lines and full-text hashes.",
        }, ensure_ascii=False) + "\n")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"결과 저장: {output_path}")


if __name__ == "__main__":
    main()
