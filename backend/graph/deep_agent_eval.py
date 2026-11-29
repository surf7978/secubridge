"""Shared graph and evidence fingerprinting for ON/OFF evaluation."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from copy import deepcopy
from datetime import datetime, timezone
from hashlib import sha256
import json
import math
import re
from typing import Any, Literal, TypedDict
from uuid import uuid4

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime

from backend.contracts import CitationMetadata
from backend.graph.deep_agent import (
    DEEP_AGENT_MAX_ATTEMPTS,
    MAX_CODE_CHARACTERS,
    MAX_QUESTION_CHARACTERS,
    DeepAgentRuntimeContext,
    run_deep_agent_node,
)
from backend.graph.deep_agent_contracts import normalize_candidates
from backend.services.llm import LLMRunUsage
from backend.services.langfuse_service import observe
from backend.graph.deep_agent_eval_nodes import (
    DeepAgentEvalState,
    verify_common_draft_node,
    write_common_draft_node,
)


def retrieval_hash(case: Mapping[str, Any]) -> str:
    """Hash the ordered evidence snapshot without serializing chunk text."""
    raw_config = case.get("retrieval_config", {})
    if raw_config is None:
        raw_config = {}
    if not isinstance(raw_config, Mapping) or len(raw_config) > 32:
        raise ValueError("RETRIEVAL_CONFIG_INVALID")
    config: dict[str, str | int | float | bool | None] = {}
    for key, value in raw_config.items():
        if (not isinstance(key, str)
                or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,63}", key) is None):
            raise ValueError("RETRIEVAL_CONFIG_INVALID")
        if isinstance(value, str) and len(value) <= 128:
            config[key] = value
        elif type(value) in (int, bool) or value is None:
            config[key] = value
        elif type(value) is float and math.isfinite(value):
            config[key] = value
        else:
            raise ValueError("RETRIEVAL_CONFIG_INVALID")
    corpus_version = case.get("corpus_version")
    if corpus_version is not None and (
        not isinstance(corpus_version, str) or not corpus_version or len(corpus_version) > 128
    ):
        raise ValueError("CORPUS_VERSION_INVALID")
    candidates = normalize_candidates(case.get("retrieval_hits"))
    rows = []
    for candidate in candidates:
        if candidate.score is not None and not math.isfinite(candidate.score):
            raise ValueError("RETRIEVAL_SCORE_INVALID")
        chunk = candidate.chunk
        rows.append({
            "chunk_id": chunk.chunk_id,
            "rank": candidate.rank,
            "score": candidate.score,
            "retrieval_method": candidate.retrieval_method,
            "doc_id": chunk.doc_id,
            "source_sha256": chunk.source_sha256,
            "text_sha256": chunk.text_sha256,
            "page_index": chunk.page_index,
            "page_label": chunk.page_label,
            "document_version": chunk.document_version,
            **{key: getattr(chunk, key) for key in CitationMetadata.model_fields
               if getattr(chunk, key) is not None},
        })
    payload = {
        "corpus_version": corpus_version,
        "retrieval_config": config,
        "hits": rows,
    }
    encoded = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    ).encode("utf-8")
    return sha256(encoded).hexdigest()




def _initialize(
    state: DeepAgentEvalState,
    runtime: Runtime[DeepAgentRuntimeContext],
) -> dict[str, Any]:
    context = getattr(runtime, "context", None)
    requested = isinstance(context, Mapping) and context.get("deep_agent_enabled") is True
    eligible = state.get("task") == "fix_plan" and state.get("evidence_sufficient") is True
    should_analyze = requested and eligible
    return {
        "analysis_memo": None,
        "deep_agent_status": "pending" if should_analyze else "skipped",
        "deep_agent_attempts": 0,
        "deep_agent_error_type": None,
        "deep_agent_prompt_version": None,
        "eval_arm": "on" if requested else "off",
        "_run_deep_agent": should_analyze,
        "_run_fix_plan": eligible,
        "draft": None,
        "draft_retest_items": [],
        "draft_status": "pending" if eligible else "skipped",
        "draft_error_type": None,
        "draft_diagnostics": None,
        "draft_schema_repair_attempts": 0,
        "verification_result": None,
        "verification_retry_count": 0,
        "comparison_status": "running" if eligible else "no_result",
    }


def _route(state: DeepAgentEvalState) -> str:
    if state.get("_run_fix_plan") is not True:
        return "no_result"
    return "analyze" if state.get("_run_deep_agent") is True else "skip"


def _skip(_: DeepAgentEvalState) -> dict[str, Any]:
    return {
        "analysis_memo": None,
        "deep_agent_status": "skipped",
        "deep_agent_attempts": 0,
        "deep_agent_error_type": None,
    }


def _after_draft(state: DeepAgentEvalState) -> str:
    return "verify" if state.get("draft_status") == "success" else "finish"


def _after_verification(state: DeepAgentEvalState) -> str:
    result = state.get("verification_result") or {}
    if result.get("passed") is True:
        return "finish"
    if result.get("status") == "rejected" and state.get("verification_retry_count", 0) < 1:
        return "revise"
    return "finish"


def _prepare_revision(state: DeepAgentEvalState) -> dict[str, Any]:
    # Preserve the retrieval snapshot; the next writer call receives the prior
    # draft and verifier feedback so it can make one bounded revision.
    return {"verification_retry_count": state.get("verification_retry_count", 0) + 1}


def _finish(state: DeepAgentEvalState) -> dict[str, Any]:
    if state.get("_run_fix_plan") is not True:
        return {"comparison_status": "no_result"}
    if state.get("draft_status") == "demo":
        return {"comparison_status": "demo"}
    if state.get("draft_status") != "success":
        return {"comparison_status": "draft_failed"}
    verification = state.get("verification_result") or {}
    if verification.get("passed") is True:
        return {"comparison_status": "answered"}
    if verification:
        return {"comparison_status": "verification_failed"}
    return {"comparison_status": "draft_failed"}


def build_deep_agent_eval_graph(
    *,
    deep_agent_node=run_deep_agent_node,
    answer_writer=write_common_draft_node,
    answer_verifier=verify_common_draft_node,
    checkpointer=None,
):
    """Build a paired graph around a fixed fix-plan retrieval snapshot."""
    builder = StateGraph(DeepAgentEvalState, context_schema=DeepAgentRuntimeContext)
    builder.add_node("initialize", _initialize)
    builder.add_node("skip_deep_agent", _skip)
    builder.add_node("deep_agent", deep_agent_node)
    builder.add_node("write_draft", answer_writer)
    builder.add_node("verify_draft", answer_verifier)
    builder.add_node("prepare_revision", _prepare_revision)
    builder.add_node("finish", _finish)
    builder.add_edge(START, "initialize")
    builder.add_conditional_edges(
        "initialize", _route,
        {"analyze": "deep_agent", "skip": "skip_deep_agent", "no_result": "finish"},
    )
    builder.add_edge("skip_deep_agent", "write_draft")
    builder.add_edge("deep_agent", "write_draft")
    builder.add_conditional_edges(
        "write_draft", _after_draft,
        {"verify": "verify_draft", "finish": "finish"},
    )
    builder.add_conditional_edges(
        "verify_draft", _after_verification,
        {"finish": "finish", "revise": "prepare_revision"},
    )
    builder.add_edge("prepare_revision", "write_draft")
    builder.add_edge("finish", END)
    return builder.compile(checkpointer=checkpointer)


class DeepAgentEvalResult(TypedDict):
    case_id: str
    pair_id: str
    retrieval_hash: str
    mode: Literal["paired_fix_plan"]
    arms: dict[str, dict[str, Any]]
    batch_usage: dict[str, Any]
    reported_model_id_status: Literal["matched", "mismatch", "unavailable"]


def _case_id_hash(case_id: str) -> str:
    return sha256(case_id.encode("utf-8")).hexdigest()[:24]

def _run_arm(graph, case: Mapping[str, Any], *, arm: Literal["off", "on"],
             pair_id: str, evidence_hash: str, batch_usage: LLMRunUsage) -> dict[str, Any]:
    deep_agent_usage = LLMRunUsage(max_attempts=DEEP_AGENT_MAX_ATTEMPTS)
    arm_usage = LLMRunUsage(max_attempts=11)
    thread_id = f"deep-agent-eval-{pair_id}-{arm}"
    state = deepcopy(dict(case))
    # A branch always starts clean, even if its source object came from a prior run.
    state.update({
        "analysis_memo": None,
        "deep_agent_status": None,
        "deep_agent_attempts": 0,
        "deep_agent_error_type": None,
        "deep_agent_prompt_version": None,
        "retrieval_hash": evidence_hash,
        "draft": None,
        "draft_retest_items": [],
        "draft_status": None,
        "draft_error_type": None,
        "draft_diagnostics": None,
        "draft_schema_repair_attempts": 0,
        "verification_result": None,
        "verification_retry_count": 0,
        "comparison_status": None,
    })
    context = {
        "deep_agent_enabled": arm == "on",
        "deep_agent_run_usage": deep_agent_usage,
        "deep_agent_batch_usage": batch_usage,
        "deep_agent_arm_usage": arm_usage,
    }
    started_at = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
    with observe("proj3.deep_agent.paired_eval_arm") as span:
        span.trace_metadata(
            run_id=uuid4().hex,
            experiment_id="deep-agent-on-off-v1",
            condition_id=f"deep_agent_{arm}",
            phase="multi_agent_eval",
            started_at_utc=started_at,
            is_official_evaluation=False,
            query_id=_case_id_hash(str(case["case_id"])),
            retrieval_hash=evidence_hash,
        )
        result = graph.invoke(
            state,
            config={"configurable": {"thread_id": thread_id}},
            context=context,
        )
    deep_agent_eligible = (
        case.get("task") == "fix_plan" and case.get("evidence_sufficient") is True
    )
    fallback = (
        arm == "on"
        and deep_agent_eligible
        and result.get("deep_agent_status") not in {"success", "demo", "skipped"}
    )
    return {
        "arm": arm,
        "thread_id": thread_id,
        "deep_agent_status": result.get("deep_agent_status", "missing"),
        "deep_agent_attempts": result.get("deep_agent_attempts", 0),
        "deep_agent_error_type": result.get("deep_agent_error_type"),
        "deep_agent_prompt_version": result.get("deep_agent_prompt_version"),
        "analysis_memo": result.get("analysis_memo"),
        "draft": result.get("draft"),
        "draft_retest_items": result.get("draft_retest_items", []),
        "draft_status": result.get("draft_status"),
        "draft_error_type": result.get("draft_error_type"),
        "draft_diagnostics": result.get("draft_diagnostics"),
        "draft_schema_repair_attempts": result.get("draft_schema_repair_attempts", 0),
        "verification_result": result.get("verification_result"),
        "verification_retry_count": result.get("verification_retry_count", 0),
        "comparison_status": result.get("comparison_status", "missing"),
        "fallback": fallback,
        "fallback_reason": (
            result.get("deep_agent_error_type") or result.get("deep_agent_status")
            if fallback
            else None
        ),
        "usage": arm_usage.snapshot(),
        "deep_agent_usage": deep_agent_usage.snapshot(),
    }


def run_paired_case(
    graph,
    case: Mapping[str, Any],
    *,
    run_id: str | None = None,
    batch_usage: LLMRunUsage | None = None,
) -> DeepAgentEvalResult:
    """Run the same fixed input once with the node OFF and once ON."""
    case_id = case.get("case_id")
    if not isinstance(case_id, str) or not case_id.strip() or len(case_id) > 128:
        raise ValueError("CASE_ID_INVALID")
    if (not isinstance(case.get("question"), str) or not case["question"].strip()
            or len(case["question"]) > MAX_QUESTION_CHARACTERS):
        raise ValueError("QUESTION_REQUIRED")
    if (not isinstance(case.get("code_snippet"), str) or not case["code_snippet"].strip()
            or len(case["code_snippet"]) > MAX_CODE_CHARACTERS):
        raise ValueError("CODE_SNIPPET_REQUIRED")
    if type(case.get("evidence_sufficient")) is not bool:
        raise ValueError("EVIDENCE_SUFFICIENCY_REQUIRED")
    if case.get("task") == "fix_plan" and case.get("evidence_sufficient") is True:
        if not normalize_candidates(case.get("retrieval_hits")):
            raise ValueError("EVAL_EVIDENCE_REQUIRED")
    evidence_hash = retrieval_hash(case)
    run_key = run_id or uuid4().hex
    pair_id = sha256(f"{run_key}\0{case_id}".encode("utf-8")).hexdigest()[:24]
    batch_usage = batch_usage or LLMRunUsage(max_attempts=DEEP_AGENT_MAX_ATTEMPTS)
    arms = {
        arm: _run_arm(
            graph, case, arm=arm, pair_id=pair_id,
            evidence_hash=evidence_hash, batch_usage=batch_usage,
        )
        for arm in ("off", "on")
    }
    off_models = {
        row.get("model") for row in arms["off"]["usage"]["requests"]
        if isinstance(row.get("model"), str) and row["model"]
    }
    on_models = {
        row.get("model") for row in arms["on"]["usage"]["requests"]
        if isinstance(row.get("model"), str) and row["model"]
    }
    if not off_models or not on_models:
        reported_model_id_status = "unavailable"
    elif len(off_models) == len(on_models) == 1 and off_models == on_models:
        reported_model_id_status = "matched"
    else:
        reported_model_id_status = "mismatch"
    return {
        "case_id": case_id,
        "pair_id": pair_id,
        "retrieval_hash": evidence_hash,
        "mode": "paired_fix_plan",
        "arms": arms,
        "batch_usage": batch_usage.snapshot(),
        "reported_model_id_status": reported_model_id_status,
    }


def run_paired_cases(
    graph,
    cases: Sequence[Mapping[str, Any]],
    *,
    run_id: str | None = None,
    max_total_attempts: int = DEEP_AGENT_MAX_ATTEMPTS,
):
    """Run a bounded input batch; duplicate case IDs are rejected."""
    cases = list(cases)
    if not cases:
        raise ValueError("EVAL_CASES_REQUIRED")
    case_ids = [case.get("case_id") for case in cases]
    if any(not isinstance(case_id, str) or not case_id.strip() for case_id in case_ids):
        raise ValueError("CASE_ID_INVALID")
    if len(case_ids) != len(set(case_ids)):
        raise ValueError("DUPLICATE_EVAL_CASE_ID")
    if type(max_total_attempts) is not int or max_total_attempts < 1:
        raise ValueError("POSITIVE_BATCH_ATTEMPT_LIMIT_REQUIRED")
    batch_id = run_id or uuid4().hex
    batch_usage = LLMRunUsage(max_attempts=max_total_attempts)
    for case in cases:
        yield run_paired_case(graph, case, run_id=batch_id, batch_usage=batch_usage)
