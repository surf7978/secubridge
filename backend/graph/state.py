"""LangGraph workflow state and server-provided runtime context (G4)."""
from typing import Any, Literal, TypedDict


class AgentState(TypedDict, total=False):
    task: Literal["map_standard", "fix_plan", "recheck_items"]
    requested_task: str
    routing_decision: dict[str, Any]
    question: str
    code_snippet: str
    scope: dict[str, str]
    query: str
    retrieval_hits: list[dict[str, Any]]
    retrieval_hash: str
    retrieval_attempts: int
    retrieval_degraded: str | None
    rerank_calls: int
    rerank_cost_usd: float | None
    evidence_sufficient: bool
    evidence_reason: str
    evidence_review: dict[str, Any] | None
    answer_requirements: list[dict[str, Any]]
    pregrade_retrieval_hash: str
    rewrite_count: int
    analysis_memo: dict[str, Any] | None
    deep_agent_status: str
    deep_agent_attempts: int
    deep_agent_error_type: str | None
    deep_agent_skip_reason: str | None
    deep_agent_prompt_version: str
    multi_agent_evidence_mapping: dict[str, Any] | None
    multi_agent_status: str
    multi_agent_attempts: int
    multi_agent_error_type: str | None
    multi_agent_retrieval_hash: str | None
    multi_agent_memo: dict[str, Any] | None
    orchestration_mode: Literal["single_agent", "deep_agent", "g4_multi_agent"]
    draft: dict[str, Any]
    citations: list[str]
    verification_result: dict[str, Any]
    verification_retry_count: int
    claims_pruned: bool
    draft_unchanged: bool
    pruned_claim_count: int
    approved: bool
    approval_reviewer_id: str
    status: str
    failure_reason: str | None


class AgentRuntimeContext(TypedDict, total=False):
    """Server-owned switches and budgets; never populate from request JSON."""

    deep_agent_enabled: bool
    task_locked: bool  # 업무 화면처럼 서버가 업무를 정한 호출이면 업무 분류 모델을 부르지 않는다
    multi_agent_enabled: bool
    orchestration_mode: Literal["single_agent", "deep_agent", "g4_multi_agent"]
    deep_agent_run_usage: Any
    workflow_run_usage: Any
    approval_reviewer_id: str
    demo_source: str
    demo_request: dict[str, Any]
    demo_record_sink: Any
    memory_context: str
    memory_count: int
    memory_characters: int
