"""Run one frozen set or an explicitly marked draft pilot through the single-agent graph.

The default command is a no-call preflight. Live runs require explicit request-
attempt and reported-cost limits. Draft pilots are never frozen or official, and
expected answers and gold chunks are never passed to the graph.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time
from uuid import uuid4

from dotenv import load_dotenv

ROOT = Path(os.environ["PROJ3_ROOT"]).resolve()  # 저장소 밖 실행기: 측정 대상 clean checkout
RUNNER_SHA256 = __import__("hashlib").sha256(Path(__file__).read_bytes()).hexdigest()
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from evals.single_agent_baseline_contracts import (
    EVALS,
    case_result,
    graph_input,
    validate_inputs,
)

RESULTS = Path(__file__).resolve().parent / "results"  # 작업트리를 깨끗하게 유지


def _git_provenance() -> tuple[str | None, bool | None]:
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, check=True,
            capture_output=True, text=True, timeout=2,
        ).stdout.strip()
        status = subprocess.run(
            ["git", "status", "--porcelain=v1", "--untracked-files=all"],
            cwd=ROOT, check=True, capture_output=True, text=True, timeout=2,
        ).stdout
        return commit, bool(status.strip())
    except (OSError, subprocess.SubprocessError):
        return None, None


def _args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=EVALS / "dataset_v2.jsonl")
    parser.add_argument("--task-map", type=Path, required=True)
    parser.add_argument("--output", help="New JSONL filename under evals/results")
    parser.add_argument("--env-file", type=Path)
    parser.add_argument("--live", action="store_true", help="Run the actual single-agent graph using OpenRouter")
    parser.add_argument("--official-evaluation", action="store_true",
                        help="Mark the run as official; requires --live and the frozen v2 dataset")
    parser.add_argument("--draft-pilot", action="store_true",
                        help="Explicitly allow dataset_v2.draft.jsonl as a non-frozen pilot")
    parser.add_argument("--max-provider-attempts", type=int,
                        help="Hard batch-wide limit, including provider retries; required with --live")
    parser.add_argument("--orchestration-mode", choices=["single_agent", "g4_multi_agent"], required=True)
    parser.add_argument("--max-cost-usd", type=float,
                        help="Stop before starting another case after reported batch cost reaches this amount")
    return parser.parse_args(argv)


def _record_evidence_steps(retriever, grader, steps: list[dict]):
    """Record per-attempt IDs for offline review without recording input or chunk text."""
    def retrieve_with_record(query, *, k):
        hits = retriever(query, k=k)
        steps.append({
            "retrieved_chunk_ids": [hit["chunk_id"] for hit in hits],
            "accepted_chunk_ids": None,
            "evidence_sufficient": False if not hits else None,
        })
        return hits

    def grade_with_record(**kwargs):
        review = grader(**kwargs)
        supported = {
            item["chunk_id"] for item in review["chunk_reviews"]
            if item["support"] != "none"
        }
        step = steps[-1]
        step["evidence_sufficient"] = review["sufficient"]
        step["accepted_chunk_ids"] = [
            chunk_id for chunk_id in step["retrieved_chunk_ids"]
            if review["sufficient"] and chunk_id in supported
        ]
        return review

    return retrieve_with_record, grade_with_record


def main(argv: list[str] | None = None) -> int:
    args = _args(sys.argv[1:] if argv is None else argv)
    try:
        if args.official_evaluation and not args.live:
            raise ValueError("OFFICIAL_EVALUATION_REQUIRES_LIVE_RUN")
        if args.draft_pilot and args.official_evaluation:
            raise ValueError("DRAFT_PILOT_CANNOT_BE_OFFICIAL")
        identity = validate_inputs(
            args.dataset, args.task_map, EVALS / "FROZEN.json",
            ROOT / "data" / "manifest.jsonl", require_v2=args.official_evaluation,
            allow_draft_pilot=args.draft_pilot,
        )
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2

    if not args.live:
        print("사전 점검 통과: 실제 모델 호출은 하지 않았습니다.")
        print(f"문항 {len(identity['rows'])}건, task map SHA-256 {identity['task_map_sha256']}")
        if args.draft_pilot:
            print("초안 파일럿이며 동결·공식 평가에 해당하지 않습니다.")
        return 0

    if type(args.max_provider_attempts) is not int or args.max_provider_attempts < 1:
        print("실제 평가에는 --max-provider-attempts를 1 이상으로 지정해야 합니다.", file=sys.stderr)
        return 2
    if (
        not isinstance(args.max_cost_usd, float)
        or not math.isfinite(args.max_cost_usd)
        or args.max_cost_usd <= 0
    ):
        print("실제 평가에는 --max-cost-usd를 0보다 큰 유한한 값으로 지정해야 합니다.", file=sys.stderr)
        return 2

    load_dotenv(args.env_file or ROOT / ".env", override=False)
    if not os.getenv("OPENROUTER_CHAT_MODEL", "").strip() or not os.getenv("OPENROUTER_API_KEY", "").strip():
        print("실제 평가에 필요한 OpenRouter 설정이 없습니다.", file=sys.stderr)
        return 2

    git_commit, git_dirty = _git_provenance()
    if git_commit is None or git_dirty is not False:
        print("공식 기준 측정은 commit 식별이 가능한 clean checkout에서만 실행합니다.", file=sys.stderr)
        return 2

    os.environ["DEMO_MODE"] = "0"
    # 두 조건의 역할 모델을 OPENROUTER_CHAT_MODEL 하나로 고정한다(공통 역할 모델 조건).
    for role_env in ("OPENROUTER_STANDARD_MODEL", "OPENROUTER_DEEP_AGENT_MODEL"):
        os.environ[role_env] = os.environ["OPENROUTER_CHAT_MODEL"]
    mode = args.orchestration_mode
    from langgraph.checkpoint.memory import MemorySaver
    from backend.graph.build import build_graph
    from backend.graph.llm_adapters import MAX_WORKFLOW_LLM_ATTEMPTS, create_workflow_adapters
    from backend.services.langfuse_service import (
        environment_name, flush_observations, observe,
    )
    from backend.services.llm import LLMCallBudgetExceeded, LLMRunUsage
    from backend.rag.retrieve import retrieve

    retrieval_steps: list[dict] = []
    adapters = create_workflow_adapters()
    recorded_retriever, adapters["evidence_grader"] = _record_evidence_steps(
        retrieve, adapters["evidence_grader"], retrieval_steps,
    )
    graph = build_graph(
        retriever=recorded_retriever,
        checkpointer=MemorySaver(),
        approval_recorder=lambda *_args: None,
        **adapters,
    )
    run_id = uuid4().hex
    started_at = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
    output_name = args.output or f"single_agent_baseline_{run_id[:12]}.jsonl"
    if Path(output_name).name != output_name or not output_name.endswith(".jsonl"):
        print("--output에는 evals/results 아래의 새 JSONL 파일명만 지정할 수 있습니다.", file=sys.stderr)
        return 2
    out = RESULTS / output_name
    RESULTS.mkdir(parents=True, exist_ok=True)
    if out.exists():
        print("결과 파일이 이미 있습니다. 새 파일명을 지정하세요.", file=sys.stderr)
        return 2

    metadata = {
        "record_type": "run_metadata", "run_id": run_id,
        "graph_version": "single-agent-v1" if mode == "single_agent" else "g4-multi-agent",
        "mode": f"live_{mode}_v2_compare", "orchestration_mode": mode,
        "runner": "3차 프로젝트/D8_단일멀티_v2/run_single_multi_v2.py", "runner_sha256": RUNNER_SHA256,
        "role_models_pinned_to_chat_model": True,
        "evaluation_tier": (
            "official" if args.official_evaluation
            else "draft_pilot" if args.draft_pilot
            else "pilot"
        ),
        "official_evaluation_candidate": args.official_evaluation,
        "dataset_frozen": identity["frozen"],
        "started_at_utc": started_at,
        "dataset": identity["dataset_name"], "dataset_version": identity["dataset_version"],
        "dataset_sha256": identity["dataset_sha256"],
        "task_map_sha256": identity["task_map_sha256"],
        "corpus_version": identity["corpus_version"],
        "corpus_manifest_sha256": identity["corpus_manifest_sha256"],
        "model_id": os.getenv("OPENROUTER_CHAT_MODEL"),
        "max_provider_attempts": args.max_provider_attempts,
        "max_cost_usd": args.max_cost_usd,
        "max_attempts_per_case": MAX_WORKFLOW_LLM_ATTEMPTS,
        "case_count": len(identity["rows"]), "git_commit": git_commit,
        "git_dirty": git_dirty, "environment": environment_name(),
    }

    completed = 0
    total_attempts = 0
    trace_count = 0
    error_count = 0
    single_agent_cases = 0
    case_usages: list[dict] = []
    observed_cost_usd = 0.0
    stop_reason = None
    experiment_id = (
        "single-multi-v2-compare-20261111"
    )
    condition_id = mode
    with out.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(metadata, ensure_ascii=False, separators=(",", ":")) + "\n")
        stream.flush()
        try:
            for row in identity["rows"]:
                case_id = row["id"]
                task = identity["task_map"][case_id]["task"]
                if stop_reason in {
                    "BATCH_PROVIDER_ATTEMPT_BUDGET_EXHAUSTED",
                    "RUN_COST_CAP_REACHED",
                    "PROVIDER_COST_UNAVAILABLE",
                }:
                    result = case_result(
                        case_id, task, None, {}, None,
                        error_type=f"NOT_RUN_{stop_reason}",
                    )
                    stream.write(json.dumps(result, ensure_ascii=False, separators=(",", ":")) + "\n")
                    stream.flush()
                    continue
                remaining = args.max_provider_attempts - total_attempts
                if remaining < 1:
                    stop_reason = "BATCH_PROVIDER_ATTEMPT_BUDGET_EXHAUSTED"
                    result = case_result(
                        case_id, task, None, {}, None,
                        error_type="NOT_RUN_BUDGET_EXHAUSTED",
                    )
                    stream.write(json.dumps(result, ensure_ascii=False, separators=(",", ":")) + "\n")
                    stream.flush()
                    continue

                usage = LLMRunUsage(max_attempts=min(MAX_WORKFLOW_LLM_ATTEMPTS, remaining))
                context = {
                    "deep_agent_enabled": False,
                    "multi_agent_enabled": mode == "g4_multi_agent",
                    "orchestration_mode": mode,
                    "workflow_run_usage": usage,
                }
                query_id = f"Q{case_id:03d}"
                trace_id = None
                graph_result = None
                error_type = None
                retrieval_steps.clear()
                case_started = time.perf_counter()
                with observe("proj3.eval.single_agent_baseline.case") as span:
                    span.trace_metadata(
                        run_id=run_id,
                        experiment_id=experiment_id,
                        condition_id=condition_id,
                        phase="single_agent_baseline",
                        started_at_utc=datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                        environment=environment_name(),
                        git_commit=git_commit,
                        git_dirty=git_dirty,
                        provenance_complete=True,
                        corpus_id=identity["corpus_version"],
                        corpus_manifest_sha256=identity["corpus_manifest_sha256"],
                        chunker_version="v2",
                        provenance_hash_format="sha256-utf8-lf-v1",
                        is_official_evaluation=args.official_evaluation,
                        eval_dataset_id=identity["dataset_name"],
                        eval_dataset_version=identity["dataset_version"],
                        eval_dataset_sha256=identity["dataset_sha256"],
                        query_id=query_id,
                        orchestration_mode=mode,
                    )
                    try:
                        graph_result = graph.invoke(
                            graph_input(row, task),
                            config={"configurable": {"thread_id": f"{run_id}-{query_id}"}},
                            context=context,
                        )
                        if isinstance(graph_result, dict):
                            status = "pending_approval" if graph_result.get("__interrupt__") else graph_result.get("status", "unknown")
                            result_status = "success" if status == "pending_approval" else (
                                "partial" if status == "no_result" else "error"
                            )
                            span.workflow_result(
                                final_status=status if status in {
                                    "pending_approval", "no_result", "approved", "rejected",
                                    "invalid_approval_decision", "started", "unknown",
                                } else "unknown",
                                result_status=result_status,
                                retrieval_attempts=graph_result.get("retrieval_attempts"),
                                rewrite_count=graph_result.get("rewrite_count"),
                                verification_retry_count=graph_result.get("verification_retry_count"),
                                deep_agent_status=graph_result.get("deep_agent_status"),
                                deep_agent_attempts=graph_result.get("deep_agent_attempts"),
                                multi_agent_status=graph_result.get("multi_agent_status"),
                                multi_agent_attempts=graph_result.get("multi_agent_attempts"),
                                citation_refs=graph_result.get("citations", []),
                            )
                        else:
                            error_type = "GRAPH_RESULT_INVALID"
                            span.workflow_result(final_status="unknown", result_status="error")
                    except LLMCallBudgetExceeded as exc:
                        error_type = type(exc).__name__
                        stop_reason = "CASE_PROVIDER_ATTEMPT_BUDGET_EXHAUSTED"
                        span.workflow_result(final_status="unknown", result_status="error")
                    except Exception as exc:
                        error_type = type(exc).__name__
                        span.workflow_result(final_status="unknown", result_status="error")
                    trace_id = span.trace_id

                usage_snapshot = usage.snapshot()
                case_elapsed_s = max(0.0, time.perf_counter() - case_started)
                case_usages.append(usage_snapshot)
                total_attempts += usage_snapshot["attempts"]
                request_costs = [request.get("cost_usd") for request in usage_snapshot["requests"]]
                known_request_costs = [cost for cost in request_costs if cost is not None]
                observed_cost_usd += sum(known_request_costs)
                rerank_cost = graph_result.get("rerank_cost_usd", 0.0) if isinstance(graph_result, dict) else 0.0
                observed_cost_usd += rerank_cost or 0.0
                if rerank_cost is None or (
                    usage_snapshot["attempts"] > 0 and len(known_request_costs) != len(request_costs)
                ):
                    stop_reason = stop_reason or "PROVIDER_COST_UNAVAILABLE"
                elif observed_cost_usd >= args.max_cost_usd:
                    stop_reason = stop_reason or "RUN_COST_CAP_REACHED"
                if trace_id:
                    trace_count += 1
                if error_type:
                    error_count += 1
                if isinstance(graph_result, dict) and graph_result.get("orchestration_mode") == mode:
                    single_agent_cases += 1
                result = case_result(
                    case_id, task, graph_result, usage_snapshot, trace_id,
                    error_type=error_type,
                    graph_elapsed_s=case_elapsed_s,
                )
                result["retrieval_steps"] = list(retrieval_steps)
                gr = graph_result if isinstance(graph_result, dict) else {}
                memo = gr.get("multi_agent_memo") if isinstance(gr.get("multi_agent_memo"), dict) else None
                result["evidence_sufficient"] = gr.get("evidence_sufficient")
                result["multi_agent_error_type"] = gr.get("multi_agent_error_type")
                result["multi_agent_route"] = memo.get("route") if memo else None
                result["multi_agent_applicable_requirement_count"] = (
                    len((memo.get("standard_evidence") or {}).get("applicable_requirements") or [])
                    if memo else None
                )
                stream.write(json.dumps(result, ensure_ascii=False, separators=(",", ":")) + "\n")
                stream.flush()
                completed += 1
                if error_type == "LLMCallBudgetExceeded":
                    stop_reason = stop_reason or "CASE_PROVIDER_ATTEMPT_BUDGET_EXHAUSTED"
        except BaseException as exc:
            stop_reason = f"RUN_INTERRUPTED_{type(exc).__name__}"
            raise
        finally:
            flushed = flush_observations()
            complete_costs = completed == len(identity["rows"]) and len(case_usages) == len(identity["rows"])
            complete_tokens = completed == len(identity["rows"]) and len(case_usages) == len(identity["rows"])
            token_values = [
                0 if row["attempts"] == 0 else row.get("total_tokens")
                for row in case_usages
            ]
            cost_complete_cases = [
                row["attempts"] == 0
                or all(request.get("cost_usd") is not None for request in row["requests"])
                for row in case_usages
            ]
            known_request_costs = [
                request["cost_usd"]
                for row in case_usages for request in row["requests"]
                if request.get("cost_usd") is not None
            ]
            complete_costs = complete_costs and len(cost_complete_cases) == len(identity["rows"]) and all(cost_complete_cases)
            executed_costs_known = all(cost_complete_cases)
            complete_tokens = complete_tokens and all(value is not None for value in token_values)
            known_cost_cases = sum(cost_complete_cases)
            usage_status = (
                "complete" if complete_costs and complete_tokens else
                "partial" if case_usages else "missing"
            )
            summary = {
                "record_type": "run_summary", "run_id": run_id,
                "completed_cases": completed,
                "total_cases": len(identity["rows"]),
                "error_cases": error_count,
                "single_agent_cases": single_agent_cases,
                "provider_attempts": total_attempts,
                "max_cost_usd": args.max_cost_usd,
                "provider_cost_usd": round(sum(known_request_costs), 8) if complete_costs else None,
                "provider_known_cost_usd_subtotal": round(sum(known_request_costs), 8),
                "provider_cost_unknown_cases": len(identity["rows"]) - known_cost_cases,
                "provider_total_tokens": sum(token_values) if complete_tokens else None,
                "provider_usage_status": usage_status,
                "provider_cost_over_cap_usd": (
                    round(max(0.0, observed_cost_usd - args.max_cost_usd), 8)
                    if executed_costs_known else None
                ),
                "trace_count": trace_count,
                "langfuse_flush_completed": flushed,
                "stop_reason": stop_reason,
                "official_evaluation": (
                    args.official_evaluation
                    and completed == len(identity["rows"])
                    and error_count == 0
                    and single_agent_cases == len(identity["rows"])
                    and usage_status == "complete"
                    and observed_cost_usd <= args.max_cost_usd
                    and stop_reason in {None, "RUN_COST_CAP_REACHED"}
                ),
                "completed_at_utc": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            }
            stream.write(json.dumps(summary, ensure_ascii=False, separators=(",", ":")) + "\n")
            stream.flush()

    print(f"평가 결과 저장: {out}")
    print(f"완료 문항 {completed}/{len(identity['rows'])}, provider attempts {total_attempts}")
    return 0 if completed == len(identity["rows"]) and stop_reason is None else 1


if __name__ == "__main__":
    raise SystemExit(main())
