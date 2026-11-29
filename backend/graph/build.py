"""Assemble the bounded remediation workflow (G4)."""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from functools import wraps
from typing import Any

from pydantic import ValidationError

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime

from backend.contracts import ComponentNotConfigured, RetrievalHit, Scope
from backend.graph.answer_flow import (
    ApprovalRecorder,
    DraftVerifier,
    RoleAgent,
    create_answer_flow,
)
from backend.graph.deep_agent import run_deep_agent_node
from backend.graph.multi_agent_flow import (
    RemediationRecheckAgent,
    StandardEvidenceAgent,
    create_multi_agent_subgraph,
)
from backend.graph.evidence_scope import filter_hits_by_scope
from backend.graph.retrieval import (
    RETRIEVAL_TOP_K,
    normalize_hits,
    retrieval_snapshot_hash,
)
from backend.graph.state import AgentRuntimeContext, AgentState
from backend.graph.workflow_contracts import EvidenceReview, TaskDecision
from backend.services.langfuse_service import current_observation, observe

MAX_REWRITES = 2
MAX_RETRIEVAL_CALLS = MAX_REWRITES + 1
_TASK_ROUTES = {
    "map_standard": "standard_mapping_agent",
    "fix_plan": "fix_plan_agent",
    "recheck_items": "recheck_agent",
}

Retriever = Callable[..., Sequence[Mapping[str, Any] | RetrievalHit]]
EvidenceGrader = Callable[..., Mapping[str, Any]]
QueryRewriter = Callable[..., str]


def _missing(name: str) -> Callable[..., Any]:
    def unavailable(*args, **kwargs):
        raise ComponentNotConfigured(name)
    return unavailable


def _observed(name: str, node: Callable[..., dict[str, Any]]):
    """Trace fixed node names only; graph state and prompts are never attached."""
    @wraps(node)
    def wrapped(state: AgentState, *args, **kwargs):
        with observe(f"proj3.graph.{name}") as span:
            span.metrics(route=name)
            span.graph_node_result(
                node_name=name,
                result_status="started",
                node_status=state.get("status"),
                retrieval_attempts=state.get("retrieval_attempts"),
                rewrite_count=state.get("rewrite_count"),
                verification_retry_count=state.get("verification_retry_count"),
                deep_agent_status=state.get("deep_agent_status"),
                deep_agent_attempts=state.get("deep_agent_attempts"),
                deep_agent_skip_reason=state.get("deep_agent_skip_reason"),
                multi_agent_status=state.get("multi_agent_status"),
                multi_agent_attempts=state.get("multi_agent_attempts"),
                multi_agent_error_type=state.get("multi_agent_error_type"),
            )
            result = node(state, *args, **kwargs)
            if not isinstance(result, Mapping):
                span.graph_node_result(node_name=name, result_status="success")
                return result

            node_status = result.get("status", state.get("status"))
            if not isinstance(node_status, str):
                node_status = None
            deep_agent_status = result.get(
                "deep_agent_status", state.get("deep_agent_status"),
            )
            if not isinstance(deep_agent_status, str):
                deep_agent_status = None
            multi_agent_status = result.get(
                "multi_agent_status", state.get("multi_agent_status"),
            )
            if not isinstance(multi_agent_status, str):
                multi_agent_status = None
            verification = result.get("verification_result", state.get("verification_result"))
            verification_valid = (
                verification.get("valid")
                if isinstance(verification, Mapping)
                and type(verification.get("valid")) is bool else None
            )
            result_status = "success"
            if node_status in {"no_result", "invalid_approval_decision"}:
                result_status = "partial"
            elif name == "deep_agent":
                if deep_agent_status in {"failed", "budget_exceeded", "invalid_output"}:
                    result_status = "partial"
                elif deep_agent_status == "skipped":
                    result_status = "skipped"
            citations = result.get("citations", state.get("citations"))
            failure_code = result.get("failure_reason", state.get("failure_reason"))
            draft = result.get("draft") or state.get("draft") or {}
            claims = draft.get("claims", []) if isinstance(draft, Mapping) else []
            span.graph_node_result(
                node_name=name,
                result_status=result_status,
                node_status=node_status,
                failure_code=failure_code,
                retrieval_attempts=result.get(
                    "retrieval_attempts", state.get("retrieval_attempts"),
                ),
                rewrite_count=result.get("rewrite_count", state.get("rewrite_count")),
                verification_retry_count=result.get(
                    "verification_retry_count", state.get("verification_retry_count"),
                ),
                evidence_sufficient=result.get(
                    "evidence_sufficient", state.get("evidence_sufficient"),
                ),
                verification_valid=verification_valid,
                verification_reason=(verification.get("reason")
                    if name in {"verify_draft", "verification_failed", "prune_rejected_claims"}
                    and isinstance(verification, Mapping) else None),
                evidence_reason=result.get("evidence_reason") if name == "grade_evidence" else None,
                routing_decision=result.get("routing_decision") if name == "supervisor" else None,
                evidence_review=result.get("evidence_review") if name == "grade_evidence" else None,
                draft_id=draft.get("draft_id") if isinstance(draft, Mapping) else None,
                code_snippet=state.get("code_snippet"),
                draft_claims=claims if name in {"standard_mapping_agent", "fix_plan_agent", "recheck_agent",
                    "verify_draft", "revise_answer", "verification_failed",
                    "prune_rejected_claims"} else None,
                claim_citations=[claim.get("citation_ids", []) for claim in claims
                                 if isinstance(claim, Mapping)] if claims else None,
                deep_agent_status=deep_agent_status,
                deep_agent_attempts=result.get(
                    "deep_agent_attempts", state.get("deep_agent_attempts"),
                ),
                deep_agent_skip_reason=result.get(
                    "deep_agent_skip_reason", state.get("deep_agent_skip_reason"),
                ),
                multi_agent_status=multi_agent_status,
                multi_agent_attempts=result.get(
                    "multi_agent_attempts", state.get("multi_agent_attempts"),
                ),
                multi_agent_error_type=result.get(
                    "multi_agent_error_type", state.get("multi_agent_error_type"),
                ),
                citation_refs=citations if isinstance(citations, (list, tuple)) else None,
            )
            return result
    return wrapped


def build_graph(
    retriever: Retriever | None = None,
    checkpointer=None,
    *,
    task_router: Callable[..., Mapping[str, Any]] | None = None,
    evidence_grader: EvidenceGrader | None = None,
    query_rewriter: QueryRewriter | None = None,
    standard_mapping_agent: RoleAgent | None = None,
    fix_plan_agent: RoleAgent | None = None,
    recheck_agent: RoleAgent | None = None,
    verifier: DraftVerifier | None = None,
    approval_recorder: ApprovalRecorder | None = None,
    standard_evidence_agent: StandardEvidenceAgent | None = None,
    remediation_recheck_agent: RemediationRecheckAgent | None = None,
):
    """Compile a graph around injectable retrieval, model and storage adapters.

    Provider-backed agents must route model calls through ``backend.services.llm``.
    Local runs use ``MemorySaver``; the application owns production checkpointer
    lifecycle and supplies a PostgreSQL implementation.
    """
    def search(state: AgentState):
        if retriever is not None:
            return retriever(state["query"], k=RETRIEVAL_TOP_K)
        from backend.rag import hybrid

        return hybrid.hybrid_retrieve(
            state["query"], question=state["question"], k=RETRIEVAL_TOP_K,
        )

    if checkpointer is None:
        checkpointer = MemorySaver()

    task_router = task_router or _missing("TASK_ROUTER")
    evidence_grader = evidence_grader or _missing("EVIDENCE_GRADER")
    query_rewriter = query_rewriter or _missing("QUERY_REWRITER")
    standard_mapping_agent = standard_mapping_agent or _missing("STANDARD_MAPPING_AGENT")
    fix_plan_agent = fix_plan_agent or _missing("FIX_PLAN_AGENT")
    recheck_agent = recheck_agent or _missing("RECHECK_AGENT")
    verifier = verifier or _missing("DRAFT_VERIFIER")
    approval_recorder = approval_recorder or _missing("APPROVAL_RECORDER")
    answers = create_answer_flow(
        standard_mapping_agent=standard_mapping_agent,
        fix_plan_agent=fix_plan_agent,
        recheck_agent=recheck_agent,
        verifier=verifier,
        approval_recorder=approval_recorder,
    )
    if standard_evidence_agent is None or remediation_recheck_agent is None:
        from backend.graph.llm_adapters import create_g4_subagent_adapters

        default_subagents = create_g4_subagent_adapters()
        standard_evidence_agent = standard_evidence_agent or default_subagents[
            "standard_evidence_agent"
        ]
        remediation_recheck_agent = remediation_recheck_agent or default_subagents[
            "remediation_recheck_agent"
        ]
    multi_agent = create_multi_agent_subgraph(
        standard_evidence_agent=standard_evidence_agent,
        remediation_recheck_agent=remediation_recheck_agent,
    )

    def supervisor(
        state: AgentState, runtime: Runtime[AgentRuntimeContext],
    ) -> dict[str, Any]:
        question = state.get("question")
        task = state.get("task")
        context = getattr(runtime, "context", None)
        if isinstance(context, Mapping) and context.get("multi_agent_enabled") is True:
            orchestration_mode = "g4_multi_agent"
        elif isinstance(context, Mapping) and context.get("deep_agent_enabled") is True:
            orchestration_mode = "deep_agent"
        else:
            orchestration_mode = "single_agent"
        if not isinstance(question, str) or not question.strip():
            raise ValueError("QUESTION_REQUIRED")
        try:
            scope = Scope.model_validate(state.get("scope"))
        except (TypeError, ValueError) as exc:
            raise ValueError("AUTHENTICATED_SCOPE_REQUIRED") from exc
        if not isinstance(task, str) or task not in _TASK_ROUTES:
            return {
                "scope": scope.model_dump(), "query": question,
                "status": "no_result", "failure_reason": "UNSUPPORTED_TASK",
                "retrieval_hits": [], "retrieval_attempts": 0,
                "retrieval_degraded": None, "rerank_calls": 0, "rerank_cost_usd": 0.0,
                "rewrite_count": 0, "verification_retry_count": 0,
                "analysis_memo": None, "deep_agent_status": "skipped",
                "deep_agent_attempts": 0, "citations": [], "approved": False,
                "multi_agent_status": "skipped", "multi_agent_attempts": 0,
                "multi_agent_error_type": None, "multi_agent_memo": None,
                "multi_agent_evidence_mapping": None,
                "multi_agent_retrieval_hash": None,
                "orchestration_mode": orchestration_mode,
            }
        initial = {
            "scope": scope.model_dump(), "query": question,
            "status": "running", "failure_reason": None,
            "retrieval_hits": [], "retrieval_hash": "",
            "retrieval_attempts": 0, "evidence_sufficient": False,
            "evidence_review": None, "answer_requirements": [],
            "pregrade_retrieval_hash": "",
            "retrieval_degraded": None, "rerank_calls": 0, "rerank_cost_usd": 0.0,
            "evidence_reason": "", "rewrite_count": 0,
            "verification_retry_count": 0, "analysis_memo": None,
            "deep_agent_status": "skipped", "deep_agent_attempts": 0,
                "deep_agent_error_type": None, "deep_agent_skip_reason": None,
                "deep_agent_prompt_version": "",
            "multi_agent_status": "skipped", "multi_agent_attempts": 0,
            "multi_agent_error_type": None, "multi_agent_memo": None,
            "multi_agent_evidence_mapping": None,
            "multi_agent_retrieval_hash": None,
            "orchestration_mode": orchestration_mode,
            "draft": {}, "citations": [], "verification_result": {},
            "claims_pruned": False, "draft_unchanged": False, "pruned_claim_count": 0,
            "approved": False,
        }
        try:
            if isinstance(context, Mapping) and context.get("task_locked") is True:
                # 서버가 업무를 정한 호출(업무 화면의 수정안 작성)은 분류 모델 없이 요청 업무를 쓴다.
                decision = TaskDecision(task=task, reason="TASK_LOCKED_BY_SERVER")
            else:
                decision = TaskDecision.model_validate(task_router(
                    question=question, requested_task=task,
                    code_snippet=state.get("code_snippet"), runtime=runtime,
                ))
        except ValueError as exc:
            if not isinstance(exc, ValidationError) and str(exc) != "SUPERVISOR_OUTPUT_INVALID":
                raise
            return {**initial, "status": "no_result",
                    "failure_reason": "SUPERVISOR_OUTPUT_INVALID"}
        initial.update(requested_task=task, routing_decision=decision.model_dump(mode="json"))
        if decision.task is None:
            initial.update(status="no_result", failure_reason="SUPERVISOR_NO_ROUTE")
        else:
            initial["task"] = decision.task
        return initial

    def retrieve_node(state: AgentState) -> dict[str, Any]:
        calls = state.get("retrieval_attempts", 0)
        if calls >= MAX_RETRIEVAL_CALLS:
            return {"status": "no_result", "failure_reason": "RETRIEVAL_BUDGET_EXHAUSTED"}
        raw_hits = search(state)
        # 다른 프로젝트의 비공개 청크는 근거 후보·상태·인용에 들어가지 않는다(화면 출처 검색과 같은 규칙, TLIVE-03 TB-05).
        project_id = (state.get("scope") or {}).get("project_id")
        hits = [
            hit for hit in normalize_hits(raw_hits)
            if hit["chunk"].get("visibility") != "project_private"
            or hit["chunk"].get("project_id") == project_id
        ]
        spent = state.get("rerank_cost_usd", 0.0)
        added = getattr(raw_hits, "rerank_cost_usd", 0.0)
        evidence_hash = retrieval_snapshot_hash(hits)
        current_observation().trace_metadata(retrieval_hash=evidence_hash)
        return {
            "retrieval_hits": hits,
            "retrieval_hash": evidence_hash,
            "retrieval_attempts": calls + 1,
            "evidence_review": None,
            "answer_requirements": [],
            # 재검색 중 한 번이라도 축소되면 그 문항은 평가에서 무효다 (EC-17).
            "retrieval_degraded": state.get("retrieval_degraded") or getattr(raw_hits, "degraded", None),
            "rerank_calls": state.get("rerank_calls", 0) + getattr(raw_hits, "rerank_calls", 0),
            "rerank_cost_usd": None if spent is None or added is None else spent + added,
        }

    def grade_evidence(
        state: AgentState, runtime: Runtime[AgentRuntimeContext],
    ) -> dict[str, Any]:
        hits = state.get("retrieval_hits", [])
        if not hits:
            return {
                "evidence_sufficient": False,
                "evidence_reason": "NO_RETRIEVAL_HITS",
                "answer_requirements": [],
            }
        try:
            result = evidence_grader(
                question=state["question"], query=state["query"],
                task=state["task"], retrieval_hits=hits, runtime=runtime,
            )
        except ValueError as exc:
            if str(exc) != "EVIDENCE_REVIEW_INVALID":
                raise
            return {"status": "no_result", "failure_reason": "EVIDENCE_REVIEW_INVALID",
                    "evidence_sufficient": False, "evidence_reason": "EVIDENCE_REVIEW_INVALID",
                    "evidence_review": None, "answer_requirements": []}
        if isinstance(result, Mapping) and "chunk_reviews" in result:
            try:
                review = EvidenceReview.model_validate(result)
                candidate_ids = {hit["chunk"]["chunk_id"] for hit in hits}
                selected = review.answerable_ids(candidate_ids)
            except ValueError as exc:
                return {"status": "no_result", "failure_reason": "EVIDENCE_REVIEW_INVALID",
                        "evidence_sufficient": False, "evidence_reason": "EVIDENCE_REVIEW_INVALID",
                        "evidence_review": None, "answer_requirements": []}
            update = {"evidence_sufficient": review.sufficient, "evidence_reason": review.reason,
                      "evidence_review": review.model_dump(mode="json"),
                      "answer_requirements": [
                          requirement.model_dump(mode="json")
                          for requirement in review.requirements
                      ],
                      "pregrade_retrieval_hash": state["retrieval_hash"]}
            if review.sufficient:
                accepted = [hit for hit in hits if hit["chunk"]["chunk_id"] in selected]
                # 질문의 연도·영문 식별자가 채택 근거에 없으면 그 근거로 답하지 않는다(과거 판본·범위 밖 질문).
                accepted, scope_reason = filter_hits_by_scope(
                    state["question"], accepted, code_snippet=state.get("code_snippet"),
                )
                if scope_reason:
                    update.update(evidence_sufficient=False, evidence_reason=scope_reason)
                    return update
                update.update(retrieval_hits=accepted, retrieval_hash=retrieval_snapshot_hash(accepted))
                current_observation().trace_metadata(retrieval_hash=update["retrieval_hash"])
            return update
        if not isinstance(result, Mapping) or type(result.get("sufficient")) is not bool:
            raise ValueError("EVIDENCE_GRADER_RESULT_INVALID")
        reason = result.get("reason", "")
        if not isinstance(reason, str):
            reason = ""
        return {
            "evidence_sufficient": result["sufficient"],
            "evidence_review": None,
            "evidence_reason": reason[:500],
            "answer_requirements": [],
        }

    def rewrite_query(
        state: AgentState, runtime: Runtime[AgentRuntimeContext],
    ) -> dict[str, Any]:
        rewrites = state.get("rewrite_count", 0)
        if rewrites >= MAX_REWRITES:
            return {"status": "no_result", "failure_reason": "REWRITE_BUDGET_EXHAUSTED"}
        try:
            rewritten = query_rewriter(
                question=state["question"], current_query=state["query"],
                task=state["task"], evidence_reason=state.get("evidence_reason", ""),
                retrieval_hits=state.get("retrieval_hits", []),
                rewrite_count=rewrites + 1, runtime=runtime,
            )
        except ValidationError:
            rewritten = None

        if not isinstance(rewritten, str) or not rewritten.strip() or len(rewritten) > 20_000:
            reason = "REWRITTEN_QUERY_INVALID"
        else:
            rewritten = rewritten.strip()
            if rewritten == state["query"].strip():
                reason = "REWRITTEN_QUERY_UNCHANGED"
            elif rewritten == state["question"].strip():
                # With two rewrites, the original question is the only earlier query.
                reason = "REWRITTEN_QUERY_REPEATED"
            else:
                return {"query": rewritten, "rewrite_count": rewrites + 1}
        return {"status": "no_result", "failure_reason": reason, "rewrite_count": rewrites + 1}

    def choose_after_grade(state: AgentState, runtime: Runtime[AgentRuntimeContext]):
        if state.get("status") == "no_result":
            return END
        if state.get("evidence_sufficient") is not True:
            return "rewrite_query" if state.get("rewrite_count", 0) < MAX_REWRITES else "no_result"
        if state["task"] == "fix_plan":
            context = getattr(runtime, "context", None)
            if isinstance(context, Mapping) and context.get("multi_agent_enabled") is True:
                return "g4_multi_agent"
            if isinstance(context, Mapping) and context.get("deep_agent_enabled") is True:
                return "deep_agent"
        return _TASK_ROUTES[state["task"]]

    def choose_after_multi_agent(state: AgentState) -> str:
        return (
            "fix_plan_agent"
            if state.get("multi_agent_status") == "success"
            else "no_result"
        )

    graph = StateGraph(AgentState, context_schema=AgentRuntimeContext)
    nodes = {
        "supervisor": supervisor,
        "retrieve": retrieve_node,
        "grade_evidence": grade_evidence,
        "rewrite_query": rewrite_query,
        "deep_agent": run_deep_agent_node,
        "g4_multi_agent": multi_agent,
        **answers.nodes,
    }
    for name, node in nodes.items():
        graph.add_node(
            name, node if name == "g4_multi_agent" else _observed(name, node),
        )

    graph.add_edge(START, "supervisor")
    graph.add_conditional_edges(
        "supervisor",
        lambda state: "retrieve" if state.get("status") != "no_result" else END,
        {"retrieve": "retrieve", END: END},
    )
    graph.add_edge("retrieve", "grade_evidence")
    graph.add_conditional_edges(
        "grade_evidence", choose_after_grade,
        {
            "rewrite_query": "rewrite_query", "deep_agent": "deep_agent",
            "g4_multi_agent": "g4_multi_agent",
            "standard_mapping_agent": "standard_mapping_agent",
            "fix_plan_agent": "fix_plan_agent", "recheck_agent": "recheck_agent",
            "no_result": "no_result", END: END,
        },
    )
    graph.add_conditional_edges(
        "rewrite_query",
        lambda state: "no_result" if state.get("status") == "no_result" else "retrieve",
        {"no_result": "no_result", "retrieve": "retrieve"},
    )
    graph.add_edge("deep_agent", "fix_plan_agent")
    graph.add_conditional_edges(
        "g4_multi_agent", choose_after_multi_agent,
        {"fix_plan_agent": "fix_plan_agent", "no_result": "no_result"},
    )
    for role_node in answers.role_node_names:
        graph.add_edge(role_node, "verify_draft")
    graph.add_conditional_edges(
        "verify_draft", answers.verification_router,
        {
            "approval_interrupt": "approval_interrupt",
            "revise_draft": "revise_draft",
            "verification_failed": "verification_failed",
            "prune_rejected_claims": "prune_rejected_claims",
            "no_result": "no_result",
        },
    )
    graph.add_edge("revise_draft", "revise_answer")
    graph.add_conditional_edges(
        "revise_answer", answers.revision_router,
        {"no_result": "no_result", "verify_draft": "verify_draft",
         "prune_rejected_claims": "prune_rejected_claims"},
    )
    graph.add_conditional_edges(
        "prune_rejected_claims", answers.prune_router,
        {"no_result": "no_result", "verify_draft": "verify_draft"},
    )
    graph.add_edge("approval_interrupt", END)
    graph.add_edge("no_result", END)
    graph.add_edge("verification_failed", END)
    return graph.compile(checkpointer=checkpointer)
