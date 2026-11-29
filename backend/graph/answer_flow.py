"""Bounded answer drafting, citation checks, verification and approval nodes."""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError
from langgraph.types import interrupt
from langgraph.runtime import Runtime

from backend.contracts import ApprovalDecision, Draft, Scope
from backend.graph.state import AgentRuntimeContext, AgentState

MAX_VERIFICATION_REVISIONS = 1
# 검증기가 번호로 지적한 주장만 빼고 다시 검증할 때 쓰는 지적 종류(RF-04).
_PRUNABLE_ISSUE_KINDS = frozenset({
    "unsupported_claim", "citation_mismatch", "scope_mismatch", "unverified_code_claim",
})

RoleAgent = Callable[..., Draft | Mapping[str, Any]]
DraftVerifier = Callable[..., bool | Mapping[str, Any]]
ApprovalRecorder = Callable[[Scope, Draft, ApprovalDecision], None]


@dataclass(frozen=True)
class AnswerFlow:
    nodes: Mapping[str, Callable[..., dict[str, Any]]]
    role_node_names: tuple[str, ...]
    verification_router: Callable[[AgentState], str]
    revision_router: Callable[[AgentState], str]
    prune_router: Callable[[AgentState], str]


def _draft(value: Draft | Mapping[str, Any]) -> Draft:
    try:
        return value if isinstance(value, Draft) else Draft.model_validate(value)
    except (ValidationError, TypeError, ValueError) as exc:
        raise ValueError("AGENT_DRAFT_INVALID") from exc


def _candidate_ids(hits: Sequence[Mapping[str, Any]]) -> set[str]:
    return {
        hit["chunk"]["chunk_id"] for hit in hits
        if isinstance(hit, Mapping)
        and isinstance(hit.get("chunk"), Mapping)
        and isinstance(hit["chunk"].get("chunk_id"), str)
    }


def _flagged_claim_numbers(verification: Any) -> set[int]:
    """검증기가 주장 번호로 지적한 주장(1부터)을 모은다. 누락 요구사항 지적은 제외한다."""
    issues = verification.get("issues") if isinstance(verification, Mapping) else None
    return {
        issue["claim_number"] for issue in issues or []
        if isinstance(issue, Mapping) and issue.get("kind") in _PRUNABLE_ISSUE_KINDS
        and type(issue.get("claim_number")) is int and issue["claim_number"] >= 1
    }


def _memo_without_retest_items(memo: Any) -> Any:
    """조치 계획 작성에는 재검사 제안(retest_items)을 넘기지 않는다.

    재검사 제안이 조치 계획 주장으로 옮겨지면 검증기가 근거 부족으로 거절하고,
    수정 단계에서도 같은 주장이 반복돼 DRAFT_UNCHANGED로 끝났다
    (멀티_수정단계_개선_사전등록_20261106.md). 원본 상태는 바꾸지 않는다.
    """
    if not isinstance(memo, Mapping):
        return memo
    review = memo.get("remediation_recheck")
    if not isinstance(review, Mapping) or "retest_items" not in review:
        return memo
    return {
        **memo,
        "remediation_recheck": {
            key: value for key, value in review.items() if key != "retest_items"
        },
    }


def create_answer_flow(
    *,
    standard_mapping_agent: RoleAgent,
    fix_plan_agent: RoleAgent,
    recheck_agent: RoleAgent,
    verifier: DraftVerifier,
    approval_recorder: ApprovalRecorder,
) -> AnswerFlow:
    """Build reusable role and approval nodes around injected business adapters."""

    def run_role_agent(
        state: AgentState, agent: RoleAgent, runtime: Runtime[AgentRuntimeContext],
        *, include_memo: bool,
    ) -> dict[str, Any]:
        memo = None
        if include_memo:
            if state.get("multi_agent_status") == "success":
                memo = _memo_without_retest_items(state.get("multi_agent_memo"))
            elif state.get("deep_agent_status") == "success":
                memo = state.get("analysis_memo")
        try:
            draft = _draft(agent(
                state,
                runtime=runtime,
                analysis_memo=memo,
                verification_feedback=state.get("verification_result", {}),
            ))
        except ValueError as exc:
            if isinstance(exc, ValidationError) or str(exc) == "AGENT_DRAFT_INVALID":
                failure = "AGENT_DRAFT_INVALID"
            elif str(exc) == "DRAFT_CITED_UNKNOWN_CHUNK":
                failure = "CITATION_OUTSIDE_CANDIDATES"
            else:
                raise
            return {"status": "no_result", "failure_reason": failure, "draft": {}, "citations": []}
        citation_ids = [
            citation_id for claim in draft.claims for citation_id in claim.citation_ids
        ]
        if not set(citation_ids).issubset(_candidate_ids(state.get("retrieval_hits", []))):
            return {
                "status": "no_result", "failure_reason": "CITATION_OUTSIDE_CANDIDATES",
                "draft": {}, "citations": [],
            }
        return {
            "draft": draft.model_dump(mode="json"),
            "citations": list(dict.fromkeys(citation_ids)),
            "status": "drafted",
        }

    def mapping_agent(
        state: AgentState, runtime: Runtime[AgentRuntimeContext],
    ) -> dict[str, Any]:
        return run_role_agent(state, standard_mapping_agent, runtime, include_memo=False)

    def remediation_agent(
        state: AgentState, runtime: Runtime[AgentRuntimeContext],
    ) -> dict[str, Any]:
        return run_role_agent(state, fix_plan_agent, runtime, include_memo=True)

    def recheck_agent_node(
        state: AgentState, runtime: Runtime[AgentRuntimeContext],
    ) -> dict[str, Any]:
        return run_role_agent(state, recheck_agent, runtime, include_memo=False)

    def verify_draft(
        state: AgentState, runtime: Runtime[AgentRuntimeContext],
    ) -> dict[str, Any]:
        if state.get("status") == "no_result" or not state.get("draft"):
            return {"verification_result": {"valid": False, "reason": "DRAFT_MISSING"}}
        draft = _draft(state["draft"])
        try:
            verifier_input = {
                "draft": draft, "question": state["question"], "task": state["task"],
                "code_snippet": state.get("code_snippet"),
                "retrieval_hits": state.get("retrieval_hits", []),
                "runtime": runtime,
            }
            answer_requirements = state.get("answer_requirements")
            if answer_requirements:
                verifier_input["answer_requirements"] = answer_requirements
            result = verifier(**verifier_input)
        except ValueError as exc:
            if str(exc) != "VERIFIER_OUTPUT_INVALID":
                raise
            return {
                "status": "no_result",
                "failure_reason": "VERIFIER_OUTPUT_INVALID",
                "verification_result": {
                    "valid": False, "reason": "VERIFIER_OUTPUT_INVALID",
                },
            }
        if type(result) is bool:
            valid, reason = result, "VERIFIED" if result else "VERIFICATION_FAILED"
        elif isinstance(result, Mapping) and type(result.get("valid")) is bool:
            valid = result["valid"]
            reason = result.get("reason", "VERIFIED" if valid else "VERIFICATION_FAILED")
            if not isinstance(reason, str):
                reason = "VERIFIER_REASON_INVALID"
        else:
            raise ValueError("DRAFT_VERIFIER_RESULT_INVALID")
        feedback = {"valid": valid, "reason": reason[:1_200]}
        if not valid and isinstance(result, Mapping) and result.get("issues"):
            feedback["issues"] = result["issues"]
        return {"verification_result": feedback}

    def revise_draft(state: AgentState) -> dict[str, Any]:
        return {"verification_retry_count": state.get("verification_retry_count", 0) + 1}

    def route_verification(state: AgentState) -> str:
        if state.get("status") == "no_result":
            return "no_result"
        if state.get("verification_result", {}).get("valid") is True:
            return "approval_interrupt"
        if state.get("verification_retry_count", 0) < MAX_VERIFICATION_REVISIONS:
            return "revise_draft"
        if (not state.get("claims_pruned")
                and _flagged_claim_numbers(state.get("verification_result"))):
            return "prune_rejected_claims"
        return "verification_failed"

    def prune_rejected_claims(state: AgentState) -> dict[str, Any]:
        """수정 후에도 반려된 초안에서 지적된 주장만 빼고 한 번 더 검증받게 한다(RF-04).

        남는 주장이 없거나 이미 한 번 뺐다면 원래 사유로 거절한다. 같은 초안이 반복된
        경우(DRAFT_UNCHANGED)도 직전 검증 지적을 그대로 쓴다.
        """
        verification = state.get("verification_result") or {}
        origin = "DRAFT_UNCHANGED" if state.get("draft_unchanged") else "verification_failed"
        flagged = _flagged_claim_numbers(verification)
        draft = _draft(state["draft"]) if state.get("draft") else None
        kept = [
            claim for number, claim in enumerate(draft.claims, 1) if number not in flagged
        ] if draft else []
        if state.get("claims_pruned") or not flagged or not kept:
            return {
                "status": "no_result", "approved": False, "failure_reason": origin,
                "verification_result": {
                    "valid": False,
                    "reason": str(verification.get("reason", "VERIFICATION_FAILED"))[:1_200],
                },
                "draft": {}, "citations": [], "draft_unchanged": False,
            }
        pruned = draft.model_copy(update={"claims": kept})
        return {
            "draft": pruned.model_dump(mode="json"),
            "citations": list(dict.fromkeys(
                citation_id for claim in kept for citation_id in claim.citation_ids
            )),
            "status": "drafted", "claims_pruned": True, "draft_unchanged": False,
            "pruned_claim_count": len(draft.claims) - len(kept),
        }

    def route_revision(state: AgentState) -> str:
        if state.get("status") == "no_result":
            return "no_result"
        if state.get("draft_unchanged"):
            return "prune_rejected_claims"
        return "verify_draft"

    def route_prune(state: AgentState) -> str:
        return "no_result" if state.get("status") == "no_result" else "verify_draft"

    def no_result(state: AgentState) -> dict[str, Any]:
        return {
            "status": "no_result", "approved": False,
            "failure_reason": state.get("failure_reason") or "EVIDENCE_INSUFFICIENT",
            "draft": {}, "citations": [],
        }

    def verification_failed(state: AgentState) -> dict[str, Any]:
        reason = state.get("verification_result", {}).get("reason", "VERIFICATION_FAILED")
        return {
            "status": "no_result", "approved": False,
            "failure_reason": "verification_failed",
            "verification_result": {"valid": False, "reason": str(reason)[:1_200]},
            "draft": {}, "citations": [],
        }

    def approval_interrupt(
        state: AgentState, runtime: Runtime[AgentRuntimeContext],
    ) -> dict[str, Any]:
        draft = _draft(state["draft"])
        response = interrupt({
            "kind": "remediation_draft_approval",
            "draft_id": draft.draft_id,
            "task": state["task"],
            "claims": [claim.model_dump(mode="json") for claim in draft.claims],
            "citations": state.get("citations", []),
        })
        try:
            decision = ApprovalDecision.model_validate(response)
        except (ValidationError, TypeError, ValueError):
            return {"status": "invalid_approval_decision", "approved": False}
        if decision.draft_id != draft.draft_id:
            return {"status": "invalid_approval_decision", "approved": False}
        scope = Scope.model_validate(state["scope"])
        context = getattr(runtime, "context", None)
        reviewer_id = context.get("approval_reviewer_id") if isinstance(context, Mapping) else None
        if reviewer_id is None:
            reviewer_id = scope.user_id
        if not decision.approved:
            return {
                "status": "rejected", "approved": False,
                "approval_reviewer_id": reviewer_id,
            }
        decision = decision.model_copy(update={"reviewer_id": reviewer_id})
        approval_recorder(scope, draft, decision)
        return {
            "status": "approved", "approved": True,
            "approval_reviewer_id": reviewer_id,
        }

    def revise_with_same_agent(
        state: AgentState, runtime: Runtime[AgentRuntimeContext],
    ) -> dict[str, Any]:
        task = state.get("task")
        agent = {
            "map_standard": standard_mapping_agent,
            "fix_plan": fix_plan_agent,
            "recheck_items": recheck_agent,
        }.get(task)
        if agent is None:
            return {
                "status": "no_result", "failure_reason": "UNSUPPORTED_TASK",
                "draft": {}, "citations": [],
            }
        previous_claims = _draft(state["draft"]).model_dump(mode="json")["claims"]
        result = run_role_agent(state, agent, runtime, include_memo=task == "fix_plan")
        if result.get("status") == "drafted" and result["draft"]["claims"] == previous_claims:
            # 같은 초안은 다시 검증하지 않고 직전 지적으로 주장 제거를 시도한다(RF-04).
            return {"status": "drafted", "draft_unchanged": True}
        return result

    nodes = {
        "standard_mapping_agent": mapping_agent,
        "fix_plan_agent": remediation_agent,
        "recheck_agent": recheck_agent_node,
        "verify_draft": verify_draft,
        "revise_draft": revise_draft,
        "revise_answer": revise_with_same_agent,
        "no_result": no_result,
        "verification_failed": verification_failed,
        "prune_rejected_claims": prune_rejected_claims,
        "approval_interrupt": approval_interrupt,
    }
    return AnswerFlow(
        nodes=nodes,
        role_node_names=("standard_mapping_agent", "fix_plan_agent", "recheck_agent"),
        verification_router=route_verification,
        revision_router=route_revision,
        prune_router=route_prune,
    )
