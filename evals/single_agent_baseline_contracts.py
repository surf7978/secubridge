"""Input and output contracts shared by the single-agent baseline runner."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVALS = ROOT / "evals"
ALLOWED_TASKS = {"map_standard", "fix_plan"}


def _read_jsonl(path: Path) -> list[dict]:
    rows: list[dict] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"INVALID_JSONL_LINE_{line_number}") from exc
        if not isinstance(row, dict):
            raise ValueError(f"JSONL_OBJECT_REQUIRED_LINE_{line_number}")
        rows.append(row)
    if not rows:
        raise ValueError("JSONL_ROWS_REQUIRED")
    return rows


def _validate_dataset_rows(rows: list[dict], dataset_name: str) -> None:
    ids: list[int] = []
    for row in rows:
        case_id = row.get("id")
        if type(case_id) is not int or case_id < 1:
            raise ValueError("EVAL_CASE_ID_INVALID")
        ids.append(case_id)
        if not isinstance(row.get("input"), str) or not row["input"].strip():
            raise ValueError(f"EVAL_INPUT_INVALID_{case_id}")
        if row.get("kind") not in {"relevant", "irrelevant"}:
            raise ValueError(f"EVAL_KIND_INVALID_{case_id}")
        if not isinstance(row.get("expected"), str) or not isinstance(row.get("gold_chunks"), list):
            raise ValueError(f"EVAL_GOLD_CONTRACT_INVALID_{case_id}")
        if not isinstance(row.get("corpus_version"), str):
            raise ValueError(f"EVAL_CORPUS_VERSION_INVALID_{case_id}")
    if len(ids) != len(set(ids)):
        raise ValueError("EVAL_CASE_ID_DUPLICATE")

    relevant = sum(row["kind"] == "relevant" for row in rows)
    irrelevant = len(rows) - relevant
    if dataset_name == "dataset_v1.jsonl":
        if (len(rows), relevant, irrelevant) != (30, 15, 15):
            raise ValueError("EVAL_V1_COUNTS_INVALID")
    elif dataset_name in {"dataset_v2.jsonl", "dataset_v2.draft.jsonl"}:
        if len(rows) < 50 or relevant != irrelevant or relevant < 25:
            raise ValueError("EVAL_V2_COUNTS_INVALID")
    else:
        raise ValueError("EVAL_DATASET_NAME_INVALID")


def _load_task_map(path: Path, dataset_ids: set[int]) -> dict[int, dict]:
    rows = _read_jsonl(path)
    tasks: dict[int, dict] = {}
    for row in rows:
        case_id = row.get("id")
        if type(case_id) is not int or case_id < 1:
            raise ValueError("TASK_MAP_ID_INVALID")
        if case_id in tasks:
            raise ValueError("TASK_MAP_ID_DUPLICATE")
        if row.get("task") not in ALLOWED_TASKS:
            raise ValueError(f"TASK_MAP_TASK_INVALID_{case_id}")
        if not isinstance(row.get("rationale"), str) or not row["rationale"].strip():
            raise ValueError(f"TASK_MAP_RATIONALE_REQUIRED_{case_id}")
        tasks[case_id] = {"task": row["task"], "rationale": row["rationale"]}
    if set(tasks) != dataset_ids:
        raise ValueError("TASK_MAP_IDS_MUST_MATCH_DATASET")
    return tasks


def validate_inputs(
    dataset_path: Path,
    task_map_path: Path,
    frozen_path: Path,
    manifest_path: Path,
    *,
    require_v2: bool,
    allow_draft_pilot: bool = False,
) -> dict:
    from backend.services.artifact_identity import sha256_utf8_lf

    dataset_path = dataset_path.resolve()
    task_map_path = task_map_path.resolve()
    if not dataset_path.is_file() or not task_map_path.is_file():
        raise ValueError("EVAL_INPUT_FILE_MISSING")
    rows = _read_jsonl(dataset_path)
    dataset_name = dataset_path.name
    _validate_dataset_rows(rows, dataset_name)
    if allow_draft_pilot and dataset_name != "dataset_v2.draft.jsonl":
        raise ValueError("DRAFT_PILOT_REQUIRES_V2_DRAFT_DATASET")
    if dataset_name == "dataset_v2.draft.jsonl" and not allow_draft_pilot:
        raise ValueError("EVAL_DRAFT_DATASET_REQUIRES_EXPLICIT_PILOT")
    if require_v2 and allow_draft_pilot:
        raise ValueError("OFFICIAL_EVALUATION_CANNOT_USE_DRAFT_PILOT")
    if require_v2 and dataset_name != "dataset_v2.jsonl":
        raise ValueError("OFFICIAL_SINGLE_AGENT_BASELINE_REQUIRES_V2")

    dataset_sha = sha256_utf8_lf(dataset_path)
    task_map_sha = sha256_utf8_lf(task_map_path)
    if allow_draft_pilot:
        frozen = False
    else:
        frozen_doc = json.loads(frozen_path.read_text(encoding="utf-8"))
        frozen_entry = frozen_doc.get(dataset_name, {})
        if frozen_entry.get("sha256") != dataset_sha:
            raise ValueError("EVAL_DATASET_NOT_FROZEN_OR_HASH_MISMATCH")
        if frozen_entry.get("count") != len(rows):
            raise ValueError("EVAL_FROZEN_COUNT_MISMATCH")
        frozen = True

    task_map = _load_task_map(task_map_path, {row["id"] for row in rows})
    manifest_sha = sha256_utf8_lf(manifest_path)
    corpus_versions = {row["corpus_version"] for row in rows}
    if corpus_versions != {manifest_sha[:12]}:
        raise ValueError("EVAL_CORPUS_VERSION_MISMATCH")

    return {
        "rows": rows,
        "task_map": task_map,
        "dataset_name": dataset_name,
        "dataset_version": dataset_name.removeprefix("dataset_").removesuffix(".jsonl"),
        "dataset_sha256": dataset_sha,
        "task_map_sha256": task_map_sha,
        "corpus_manifest_sha256": manifest_sha,
        "corpus_version": next(iter(corpus_versions)),
        "frozen": frozen,
    }


def graph_input(row: dict, task: str) -> dict:
    """Build only the model-facing input; gold fields and task rationale stay out."""
    return {
        "task": task,
        "question": row["input"],
        "code_snippet": None,
        "scope": {"user_id": "single-agent-eval", "project_id": "proj3-baseline"},
    }


def case_result(case_id: int, task: str, graph_result: dict | None,
                usage: dict, trace_id: str | None, *, error_type: str | None = None,
                graph_elapsed_s: float | None = None) -> dict:
    result = graph_result if isinstance(graph_result, dict) else {}
    interrupted = bool(result.get("__interrupt__"))
    final_status = "pending_approval" if interrupted else result.get("status", "unknown")
    draft = result.get("draft") if isinstance(result.get("draft"), dict) else {}
    verification = result.get("verification_result")
    verification_valid = (
        verification.get("valid") if isinstance(verification, dict)
        and type(verification.get("valid")) is bool else None
    )
    return {
        "record_type": "case_result",
        "case_id": f"Q{case_id:03d}",
        "id": case_id,
        "task": task,
        "execution_status": (
            "not_run" if error_type and error_type.startswith("NOT_RUN_")
            else "error" if error_type else "completed"
        ),
        "error_type": error_type,
        "final_status": final_status,
        "failure_reason": result.get("failure_reason"),
        "orchestration_mode": result.get("orchestration_mode"),
        "deep_agent_status": result.get("deep_agent_status"),
        "deep_agent_attempts": result.get("deep_agent_attempts"),
        "multi_agent_status": result.get("multi_agent_status"),
        "multi_agent_attempts": result.get("multi_agent_attempts"),
        "retrieval_attempts": result.get("retrieval_attempts"),
        "retrieval_degraded": result.get("retrieval_degraded"),
        "valid_for_scoring": result.get("retrieval_degraded") is None,
        "rerank_calls": result.get("rerank_calls"),
        "rerank_cost_usd": result.get("rerank_cost_usd"),
        "rewrite_count": result.get("rewrite_count"),
        "verification_retry_count": result.get("verification_retry_count"),
        "verification_valid": verification_valid,
        "retrieval_hash": result.get("retrieval_hash"),
        "citation_ids": result.get("citations", []),
        "draft": draft,
        "usage": usage,
        "graph_elapsed_s": graph_elapsed_s,
        "langfuse_trace_id": trace_id,
        "score_status": "pending_human_review",
    }
