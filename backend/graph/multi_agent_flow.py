"""Bounded G4 specialist subgraph with input-dependent routing; root-workflow routing is separate."""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from copy import deepcopy
from functools import wraps
from typing import Any, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from pydantic import ValidationError

from backend.contracts import G4_MULTI_AGENT_ERROR_CODES
from backend.graph.multi_agent_contracts import (
    G4_SUBAGENT_TOOLS,
    G4RouteDecision,
    MultiAgentMemo,
    RemediationRecheckReview,
    StandardEvidenceReview,
)
from backend.graph.retrieval import retrieval_snapshot_hash
from backend.graph.state import AgentRuntimeContext, AgentState
from backend.services.langfuse_service import observe, record_output_failure
from backend.services.llm import LLMCallBudgetExceeded

class G4Input(TypedDict, total=False):
    """루트 상태에서 G4 서브그래프로 들어오는 값만 정의한다."""

    task: str
    question: str
    code_snippet: str
    retrieval_hits: list[dict[str, Any]]
    retrieval_hash: str
    evidence_sufficient: bool
    status: str


class G4Output(TypedDict, total=False):
    """G4 서브그래프가 루트 상태에 돌려주는 값만 정의한다."""

    failure_reason: str | None
    multi_agent_status: str
    multi_agent_attempts: int
    multi_agent_error_type: str | None
    multi_agent_retrieval_hash: str | None
    multi_agent_evidence_mapping: dict[str, Any] | None
    multi_agent_memo: dict[str, Any] | None


class G4State(G4Input, G4Output, total=False):
    """G4 내부 전용 상태. g4_* 키는 루트로 나가지 않는다."""

    g4_remediation_mode: Literal["code_specific", "general"]


StandardEvidenceAgent = Callable[..., StandardEvidenceReview | Mapping[str, Any]]
RemediationRecheckAgent = Callable[..., RemediationRecheckReview | Mapping[str, Any]]

_INVALID_OUTPUT_CODES = {
    "G4_RETRIEVAL_HASH_MISMATCH",
    "G4_RETRIEVAL_SNAPSHOT_INVALID",
    "G4_SUBAGENT_INPUT_INVALID",
    "G4_SUBAGENT_OUTPUT_INVALID",
    "G4_SUBAGENT_CITATION_OUTSIDE_CANDIDATES",
    "G4_SUBAGENT_CITATION_NOT_READ",
    "G4_SUBAGENT_DEMO_RECORDING_REQUIRED",
    "G4_DUPLICATE_EVIDENCE_CHUNK_ID",
    "G4_EVIDENCE_REVIEW_EMPTY",
    "G4_REMEDIATION_REVIEW_EMPTY",
    "G4_ROUTE_INVALID",
}
_SAFE_MULTI_AGENT_ERRORS = G4_MULTI_AGENT_ERROR_CODES


def _candidate_ids(hits: Sequence[Mapping[str, Any]]) -> set[str]:
    return {
        hit["chunk"]["chunk_id"] for hit in hits
        if isinstance(hit, Mapping)
        and isinstance(hit.get("chunk"), Mapping)
        and isinstance(hit["chunk"].get("chunk_id"), str)
    }


def _validated_snapshot(state: AgentState) -> tuple[set[str], str]:
    hits = state.get("retrieval_hits", [])
    if not isinstance(hits, Sequence) or isinstance(hits, (str, bytes)) or not hits:
        raise ValueError("G4_RETRIEVAL_SNAPSHOT_INVALID")
    current_hash = retrieval_snapshot_hash(hits)
    if state.get("retrieval_hash") != current_hash:
        raise ValueError("G4_RETRIEVAL_HASH_MISMATCH")
    return _candidate_ids(hits), current_hash


def _agent_input(state: AgentState, *, include_code: bool) -> AgentState:
    """Project workflow state to each specialist's least-privilege input."""
    payload: AgentState = {
        "task": state.get("task"),
        "question": state.get("question"),
        "retrieval_hits": deepcopy(state.get("retrieval_hits", [])),
        "retrieval_hash": state.get("retrieval_hash"),
    }
    if include_code:
        payload["code_snippet"] = state.get("code_snippet")
    return payload


def _validated_result(schema, value, candidate_ids: set[str]):
    try:
        result = value if isinstance(value, schema) else schema.model_validate(value)
    except (ValidationError, TypeError, ValueError) as exc:
        record_output_failure(schema, exc, origin="backend.graph.multi_agent_flow._validated_result")
        raise ValueError("G4_SUBAGENT_OUTPUT_INVALID") from exc

    if isinstance(result, StandardEvidenceReview):
        references = [
            item.evidence_chunk_ids for item in result.applicable_requirements
        ]
    elif isinstance(result, RemediationRecheckReview):
        references = [
            item.evidence_chunk_ids
            for item in [*result.candidate_fixes, *result.retest_items]
        ]
    else:
        raise ValueError("G4_SUBAGENT_OUTPUT_INVALID")
    if any(not set(ids).issubset(candidate_ids) for ids in references):
        raise ValueError("G4_SUBAGENT_CITATION_OUTSIDE_CANDIDATES")
    return result


def _failure(error: Exception, attempts: int) -> dict[str, Any]:
    record_output_failure(None, error, origin="backend.graph.multi_agent_flow._failure")
    if isinstance(error, LLMCallBudgetExceeded):
        status, error_type = "budget_exceeded", "G4_SUBAGENT_BUDGET_EXCEEDED"
    else:
        code = str(error) if isinstance(error, ValueError) else ""
        error_type = code if code in _SAFE_MULTI_AGENT_ERRORS else "G4_SUBAGENT_INVOCATION_FAILED"
        status = "invalid_output" if error_type in _INVALID_OUTPUT_CODES else "failed"
    return {
        "failure_reason": error_type,
        "multi_agent_status": status,
        "multi_agent_attempts": attempts,
        "multi_agent_error_type": error_type,
        "multi_agent_retrieval_hash": None,
        "multi_agent_evidence_mapping": None,
        "multi_agent_memo": None,
    }


def _usage_attempts(runtime: Runtime[AgentRuntimeContext]) -> int | None:
    context = getattr(runtime, "context", None)
    usage = context.get("workflow_run_usage") if isinstance(context, Mapping) else None
    try:
        snapshot = usage.snapshot() if callable(getattr(usage, "snapshot", None)) else None
    except Exception:
        return None
    attempts = snapshot.get("attempts") if isinstance(snapshot, Mapping) else None
    return attempts if type(attempts) is int and attempts >= 0 else None


def _traced_node(name: str, node, *, subagent_role: str | None = None):
    @wraps(node)
    def wrapped(state: G4State, *args, **kwargs):
        runtime = kwargs.get("runtime")
        if runtime is None and args:
            runtime = args[0]
        before = _usage_attempts(runtime) if runtime is not None else None
        with observe(f"proj3.graph.{name}") as span:
            retrieval_hash = state.get("retrieval_hash")
            span.trace_metadata(
                experiment_id="g4-multi-agent-orchestration",
                condition_id="g4-multi-agent",
                phase="workflow_runtime",
                retrieval_hash=retrieval_hash,
                orchestration_mode="g4_multi_agent",
                subagent_role=subagent_role,
            )
            span.graph_node_result(
                node_name=name,
                result_status="started",
                node_status=state.get("status"),
                multi_agent_status=state.get("multi_agent_status"),
                multi_agent_attempts=state.get("multi_agent_attempts"),
            )
            result = node(state, *args, **kwargs)
            after = _usage_attempts(runtime) if runtime is not None else None
            provider_attempts = (
                max(0, after - before)
                if before is not None and after is not None else None
            )
            status = result.get("multi_agent_status")
            result_status = (
                "partial" if status in {"failed", "budget_exceeded", "invalid_output"}
                else "skipped" if status == "skipped" else "success"
            )
            review = None
            if subagent_role == "standard_evidence":
                review = result.get("multi_agent_evidence_mapping")
            elif subagent_role == "remediation_recheck":
                memo = result.get("multi_agent_memo")
                if isinstance(memo, Mapping):
                    review = memo.get("remediation_recheck")
            span.graph_node_result(
                node_name=name,
                result_status=result_status,
                node_status=state.get("status"),
                failure_code=result.get("multi_agent_error_type"),
                multi_agent_status=status,
                multi_agent_attempts=result.get("multi_agent_attempts"),
                multi_agent_llm_attempts=provider_attempts,
                specialist_review=review,
            )
            return result
    return wrapped


def create_multi_agent_subgraph(
    *,
    standard_evidence_agent: StandardEvidenceAgent,
    remediation_recheck_agent: RemediationRecheckAgent,
):
    """Build the G4 supervisor and its two specialists with input-dependent routing.

    The supervisor always starts with standard evidence mapping. It runs the
    remediation/recheck specialist only when that mapping confirms at least one
    applicable requirement; otherwise it ends with an evidence-only memo. Code
    presence selects the remediation mode. The subgraph owns its own state schema
    and returns only ``multi_agent_*`` keys to the root workflow.
    """

    def supervisor(
        state: G4State, runtime: Runtime[AgentRuntimeContext],
    ) -> dict[str, Any]:
        context = getattr(runtime, "context", None)
        if isinstance(context, Mapping) and context.get("deep_agent_enabled") is True:
            return _failure(ValueError("G4_ORCHESTRATION_MODE_CONFLICT"), 0)
        if (
            state.get("task") != "fix_plan"
            or state.get("evidence_sufficient") is not True
        ):
            return {
                "multi_agent_status": "skipped",
                "multi_agent_attempts": 0,
                "multi_agent_error_type": None,
                "multi_agent_retrieval_hash": None,
                "multi_agent_evidence_mapping": None,
                "multi_agent_memo": None,
            }
        try:
            _validated_snapshot(state)
        except Exception as exc:
            return _failure(exc, 0)
        code_snippet = state.get("code_snippet")
        has_code = isinstance(code_snippet, str) and bool(code_snippet.strip())
        return {
            "multi_agent_status": "running",
            "multi_agent_attempts": 0,
            "multi_agent_error_type": None,
            "multi_agent_retrieval_hash": None,
            "multi_agent_evidence_mapping": None,
            "multi_agent_memo": None,
            "g4_remediation_mode": "code_specific" if has_code else "general",
        }

    def route_after_supervisor(state: G4State) -> str:
        if state.get("multi_agent_status") == "running":
            return "g4_standard_evidence_agent"
        return END

    def route_after_standard_evidence(state: G4State) -> str:
        """기준·근거 결과를 보고 조치·재검사를 부를지 정한다."""
        if state.get("multi_agent_status") != "evidence_mapped":
            return END
        mapping = state.get("multi_agent_evidence_mapping")
        requirements = mapping.get("applicable_requirements") if isinstance(mapping, Mapping) else None
        if requirements:
            return "g4_remediation_recheck_agent"
        return "g4_evidence_only_memo"

    def finish_with_evidence_only(state: G4State) -> dict[str, Any]:
        """적용 요건이 없으면 조치 근거가 없으므로 기준·근거 메모만 넘긴다."""
        attempts = state.get("multi_agent_attempts", 0)
        try:
            candidate_ids, retrieval_hash = _validated_snapshot(state)
            if state.get("multi_agent_retrieval_hash") != retrieval_hash:
                raise ValueError("G4_RETRIEVAL_HASH_MISMATCH")
            evidence = _validated_result(
                StandardEvidenceReview,
                state.get("multi_agent_evidence_mapping"),
                candidate_ids,
            )
            memo = MultiAgentMemo(
                retrieval_hash=retrieval_hash,
                route=G4RouteDecision(
                    subagents=["standard_evidence"],
                    reason="NO_APPLICABLE_REQUIREMENT",
                    remediation_mode=None,
                ),
                standard_evidence=evidence,
                remediation_recheck=None,
            )
        except Exception as exc:
            return _failure(exc, attempts)
        return {
            "multi_agent_status": "success",
            "multi_agent_attempts": attempts,
            "multi_agent_error_type": None,
            "multi_agent_retrieval_hash": retrieval_hash,
            "multi_agent_evidence_mapping": None,
            "multi_agent_memo": memo.model_dump(mode="json"),
        }

    def map_standard_evidence(
        state: G4State, runtime: Runtime[AgentRuntimeContext],
    ) -> dict[str, Any]:
        previous_attempts = state.get("multi_agent_attempts", 0)
        attempts = previous_attempts + 1 if type(previous_attempts) is int and previous_attempts >= 0 else 1
        try:
            candidate_ids, retrieval_hash = _validated_snapshot(state)
            raw_result = standard_evidence_agent(
                _agent_input(state, include_code=False), runtime=runtime,
            )
            result = _validated_result(StandardEvidenceReview, raw_result, candidate_ids)
        except Exception as exc:
            return _failure(exc, attempts)
        return {
            "multi_agent_status": "evidence_mapped",
            "multi_agent_attempts": attempts,
            "multi_agent_error_type": None,
            "multi_agent_retrieval_hash": retrieval_hash,
            "multi_agent_evidence_mapping": result.model_dump(mode="json"),
            "multi_agent_memo": None,
        }

    def plan_remediation_and_rechecks(
        state: G4State, runtime: Runtime[AgentRuntimeContext],
    ) -> dict[str, Any]:
        previous_attempts = state.get("multi_agent_attempts", 0)
        attempts = previous_attempts + 1 if type(previous_attempts) is int and previous_attempts >= 0 else 1
        try:
            candidate_ids, retrieval_hash = _validated_snapshot(state)
            if (
                state.get("multi_agent_status") != "evidence_mapped"
                or state.get("multi_agent_retrieval_hash") != retrieval_hash
            ):
                raise ValueError("G4_RETRIEVAL_HASH_MISMATCH")
            evidence = _validated_result(
                StandardEvidenceReview,
                state.get("multi_agent_evidence_mapping"),
                candidate_ids,
            )
            raw_result = remediation_recheck_agent(
                _agent_input(state, include_code=True),
                runtime=runtime,
                standard_evidence=evidence.model_dump(mode="json"),
            )
            result = _validated_result(RemediationRecheckReview, raw_result, candidate_ids)
            code_snippet = state.get("code_snippet")
            if not (isinstance(code_snippet, str) and code_snippet.strip()) and (
                result.code_specific_analysis_available
            ):
                raise ValueError("G4_SUBAGENT_OUTPUT_INVALID")
            memo = MultiAgentMemo(
                retrieval_hash=retrieval_hash,
                route=G4RouteDecision(
                    subagents=["standard_evidence", "remediation_recheck"],
                    reason="APPLICABLE_REQUIREMENTS_FOUND",
                    remediation_mode=state.get("g4_remediation_mode", "general"),
                ),
                standard_evidence=evidence,
                remediation_recheck=result,
            )
        except Exception as exc:
            return _failure(exc, attempts)
        return {
            "multi_agent_status": "success",
            "multi_agent_attempts": attempts,
            "multi_agent_error_type": None,
            "multi_agent_retrieval_hash": retrieval_hash,
            "multi_agent_evidence_mapping": None,
            "multi_agent_memo": memo.model_dump(mode="json"),
        }

    graph = StateGraph(
        G4State,
        context_schema=AgentRuntimeContext,
        input_schema=G4Input,
        output_schema=G4Output,
    )
    graph.add_node(
        "g4_multi_agent_supervisor",
        _traced_node("g4_multi_agent_supervisor", supervisor),
    )
    graph.add_node(
        "g4_standard_evidence_agent",
        _traced_node(
            "g4_standard_evidence_agent", map_standard_evidence,
            subagent_role="standard_evidence",
        ),
    )
    graph.add_node(
        "g4_remediation_recheck_agent",
        _traced_node(
            "g4_remediation_recheck_agent", plan_remediation_and_rechecks,
            subagent_role="remediation_recheck",
        ),
    )
    graph.add_edge(START, "g4_multi_agent_supervisor")
    graph.add_conditional_edges(
        "g4_multi_agent_supervisor",
        route_after_supervisor,
        {"g4_standard_evidence_agent": "g4_standard_evidence_agent", END: END},
    )
    graph.add_node(
        "g4_evidence_only_memo",
        _traced_node("g4_evidence_only_memo", finish_with_evidence_only),
    )
    graph.add_conditional_edges(
        "g4_standard_evidence_agent",
        route_after_standard_evidence,
        {
            "g4_remediation_recheck_agent": "g4_remediation_recheck_agent",
            "g4_evidence_only_memo": "g4_evidence_only_memo",
            END: END,
        },
    )
    graph.add_edge("g4_remediation_recheck_agent", END)
    graph.add_edge("g4_evidence_only_memo", END)
    return graph.compile()
