"""공통 계측. 생성 observation의 실제 모델 입출력 기록을 지원한다."""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from functools import lru_cache, wraps
from hashlib import sha256
import json
from math import isfinite
import os
from pathlib import Path
import re
import subprocess
from threading import Event, Lock, Thread
from urllib.parse import urlsplit
from uuid import uuid4

from dotenv import load_dotenv

_depth = ContextVar("langfuse_depth", default=0)
_active = ContextVar("langfuse_observation", default=None)
_content_suppressed = ContextVar("langfuse_content_suppressed", default=False)
_flush_lock = Lock()
_pending = None
_UNSET = object()
_IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$")
_SHA256 = re.compile(r"^[a-f0-9]{64}$")
_COMMIT = re.compile(r"^[a-f0-9]{7,40}$")
_PHASES = {"retrieval_baseline", "generation_smoke", "model_selection",
           "single_agent_baseline", "multi_agent_eval", "workflow_runtime",
           "official_eval"}
_RETRIEVAL_METHODS = {"bm25", "dense", "rrf", "hybrid_rerank", "hybrid_rrf", "bm25_only"}
_SCORE_NAMES = {"bm25", "cosine_similarity", "reciprocal_rank_fusion", "llm_relevance",
                "cohere_relevance", "bge_relevance"}
_EVAL_SCORE_NAMES = {
    f"{method}_{metric}"
    for method in ("bm25", "dense", "rrf")
    for metric in ("recall_at_5", "recall_at_10", "mrr", "ndcg_at_10")
}
_RESULT_STATUSES = {"started", "success", "partial", "error", "skipped"}
_FAILURE_STAGES = {"client_initialization", "request_budget", "provider_request",
                   "response_processing", "retry_backoff", "callback_lifecycle"}
_USAGE_STATUSES = {"missing", "partial", "complete"}
_GRAPH_NODES = {
    "supervisor", "retrieve", "grade_evidence", "rewrite_query", "deep_agent",
    "g4_multi_agent_supervisor", "g4_standard_evidence_agent",
    "g4_remediation_recheck_agent", "g4_evidence_only_memo",
    "standard_mapping_agent", "fix_plan_agent", "recheck_agent", "verify_draft",
    "revise_draft", "revise_answer", "no_result", "verification_failed",
    "prune_rejected_claims", "approval_interrupt",
}
_GRAPH_STATUSES = {
    "running", "drafted", "no_result", "approved", "rejected",
    "invalid_approval_decision",
}
_WORKFLOW_STATUSES = _GRAPH_STATUSES | {"pending_approval", "started", "unknown"}
_DEEP_AGENT_STATUSES = {
    "skipped", "success", "failed", "demo", "budget_exceeded", "invalid_output",
}
_DEEP_AGENT_SKIP_REASONS = {"CODE_SNIPPET_MISSING"}
_MULTI_AGENT_STATUSES = {
    "skipped", "running", "evidence_mapped", "success", "failed",
    "budget_exceeded", "invalid_output",
}
_MULTI_AGENT_ERRORS = {
    "G4_RETRIEVAL_HASH_MISMATCH", "G4_RETRIEVAL_SNAPSHOT_INVALID",
    "G4_SUBAGENT_INPUT_INVALID", "G4_SUBAGENT_OUTPUT_INVALID",
    "G4_SUBAGENT_CITATION_OUTSIDE_CANDIDATES",
    "G4_SUBAGENT_CITATION_NOT_READ",
    "G4_SUBAGENT_DEMO_RECORDING_REQUIRED",
    "G4_DUPLICATE_EVIDENCE_CHUNK_ID", "G4_EVIDENCE_REVIEW_EMPTY",
    "G4_REMEDIATION_REVIEW_EMPTY", "G4_SUBAGENT_BUDGET_EXCEEDED",
    "G4_CODE_ANALYSIS_WITHOUT_CODE",
    "G4_SUBAGENT_INVOCATION_FAILED", "G4_ORCHESTRATION_MODE_CONFLICT",
}
_FAILURE_CODES = {
    "SUPERVISOR_OUTPUT_INVALID", "SUPERVISOR_NO_ROUTE", "EVIDENCE_REVIEW_INVALID",
    "UNSUPPORTED_TASK", "RETRIEVAL_BUDGET_EXHAUSTED", "REWRITE_BUDGET_EXHAUSTED",
    "AGENT_DRAFT_INVALID", "CITATION_OUTSIDE_CANDIDATES", "EVIDENCE_INSUFFICIENT",
    "verification_failed", "VERIFIER_OUTPUT_INVALID", "DRAFT_UNCHANGED",
    "REWRITTEN_QUERY_UNCHANGED", "REWRITTEN_QUERY_INVALID", "REWRITTEN_QUERY_REPEATED",
    *_MULTI_AGENT_ERRORS,
}
_TRACE_LINK_KEYS = frozenset({
    "run_id", "experiment_id", "condition_id", "phase", "started_at_utc",
    "environment", "git_commit", "git_dirty", "provenance_complete", "corpus_id",
    "corpus_manifest_sha256", "chunker_version", "is_official_evaluation",
    "eval_dataset_id", "eval_dataset_version", "eval_dataset_sha256",
    "provenance_hash_format", "query_id", "retrieval_hash", "orchestration_mode",
    "subagent_role", "execution_id",
})
_MAX_TRACE_CITATIONS = 20
_RETRIEVAL_PARAMETERS = {"ngram_n", "k1", "b", "device", "normalized_embeddings",
                         "similarity", "rrf_k"}
_TOOL_ERROR_CODES = {
    "CANDIDATE_CHUNK_NOT_FOUND", "CANDIDATE_READ_CALL_BUDGET_EXCEEDED",
    "CANDIDATE_READ_SIZE_BUDGET_EXCEEDED", "TOOL_EXECUTION_FAILED",
}


def _safe_identifier(value):
    return isinstance(value, str) and _IDENTIFIER.fullmatch(value) is not None


def _is_utc_timestamp(value):
    if not isinstance(value, str) or len(value) > 40:
        return False
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed.tzinfo is not None and parsed.utcoffset() == timezone.utc.utcoffset(parsed)
    except ValueError:
        return False


def _environment_name():
    value = os.getenv("LANGFUSE_ENVIRONMENT", "local")
    return value if _safe_identifier(value) else "local"


@contextmanager
def suppress_workflow_content(suppress: bool):
    """Prevent memory-derived content from being exported on this execution."""
    token = _content_suppressed.set(suppress or _content_suppressed.get())
    try:
        yield
    finally:
        _content_suppressed.reset(token)


def _generation_content_enabled():
    return not _content_suppressed.get() and os.getenv("LANGFUSE_CAPTURE_GENERATION_CONTENT", "0") == "1"


def environment_name():
    """Return the validated Langfuse environment label."""
    return _environment_name()


@lru_cache(maxsize=1)
def runtime_git_provenance():
    """Return cached commit and dirty state; never expose local paths or diffs."""
    root = Path(__file__).resolve().parents[2]
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=root, check=True,
            capture_output=True, text=True, timeout=2,
        ).stdout.strip()
        status = subprocess.run(
            ["git", "status", "--porcelain=v1", "--untracked-files=all"],
            cwd=root, check=True, capture_output=True, text=True, timeout=2,
        ).stdout
        return commit, bool(status.strip())
    except (OSError, subprocess.SubprocessError):
        return None, None


@lru_cache(maxsize=1)
def get_client():
    # The keyless demo path must never export requests or traces.
    if os.getenv("DEMO_MODE", "1") == "1":
        return None
    if os.getenv("LANGFUSE_ENABLED", "1") == "0":
        return None
    try:
        load_dotenv(Path(__file__).resolve().parents[2] / ".env", override=False)
        if os.getenv("LANGFUSE_ENABLED", "1") == "0":
            return None
        base = os.getenv("LANGFUSE_BASE_URL", "").strip().rstrip("/")
        public = os.getenv("LANGFUSE_PUBLIC_KEY", "").strip()
        secret = os.getenv("LANGFUSE_SECRET_KEY", "").strip()
        url = urlsplit(base)
        if (not public or not secret or url.scheme != "https" or not url.hostname
                or url.username or url.password or url.query or url.fragment or url.path):
            return None
        from langfuse import Langfuse
        return Langfuse(public_key=public, secret_key=secret, base_url=base, timeout=2,
                        environment=_environment_name(),
                        should_export_span=lambda span: span.name.startswith("proj3."))
    except Exception:
        return None


class Observation:
    def __init__(self, span=None):
        self._span = span
        self._metadata = {}
        self._verification_issues = []

    def set_verification_issues(self, issues):
        """Keep the verifier's validated codes and draft references on this span."""
        self._verification_issues = issues

    @property
    def trace_id(self):
        return getattr(self._span, "trace_id", None)

    @property
    def id(self):
        return getattr(self._span, "id", None)

    def _update(self, **kwargs):
        try:
            incoming = kwargs.pop("metadata", None)
            if isinstance(incoming, dict):
                self._metadata.update(incoming)
                kwargs["metadata"] = dict(self._metadata)
            if self._span is not None:
                self._span.update(**kwargs)
        except Exception:
            pass

    def trace_metadata(
        self, *, run_id=None, experiment_id=None, condition_id=None, phase=None,
        started_at_utc=None, environment=None, git_commit=None, git_dirty=None,
        provenance_complete=None, corpus_id=None, corpus_manifest_sha256=None,
        chunker_version=None, is_official_evaluation=None, eval_dataset_id=None,
        eval_dataset_version=None, eval_dataset_sha256=None,
        provenance_hash_format=None, query_id=None, retrieval_hash=None,
        orchestration_mode=None, subagent_role=None, execution_id=None,
    ):
        """Record only allowlisted provenance identifiers; never accepts query text."""
        values = {"trace_schema_version": "proj3.trace.v1"}
        for key, value in {
            "run_id": run_id, "experiment_id": experiment_id,
            "condition_id": condition_id, "environment": environment,
            "corpus_id": corpus_id, "chunker_version": chunker_version,
            "eval_dataset_id": eval_dataset_id,
            "eval_dataset_version": eval_dataset_version, "query_id": query_id,
            "execution_id": execution_id,
        }.items():
            if value is not None:
                if not _safe_identifier(value):
                    return False
                values[key] = value
        if orchestration_mode is not None:
            if orchestration_mode not in {"single_agent", "deep_agent", "g4_multi_agent"}:
                return False
            values["orchestration_mode"] = orchestration_mode
        if subagent_role is not None:
            if subagent_role not in {"standard_evidence", "remediation_recheck"}:
                return False
            values["subagent_role"] = subagent_role
        if phase is not None:
            if not isinstance(phase, str) or phase not in _PHASES:
                return False
            values["phase"] = phase
        if started_at_utc is not None:
            if not _is_utc_timestamp(started_at_utc):
                return False
            values["started_at_utc"] = started_at_utc
        if git_commit is not None:
            if not isinstance(git_commit, str) or not _COMMIT.fullmatch(git_commit):
                return False
            values["git_commit"] = git_commit
        for key, value in {
            "git_dirty": git_dirty,
            "provenance_complete": provenance_complete,
            "is_official_evaluation": is_official_evaluation,
        }.items():
            if value is not None:
                if type(value) is not bool:
                    return False
                values[key] = value
        for key, value in {
            "corpus_manifest_sha256": corpus_manifest_sha256,
            "eval_dataset_sha256": eval_dataset_sha256,
            "retrieval_hash": retrieval_hash,
        }.items():
            if value is not None:
                if not isinstance(value, str) or not _SHA256.fullmatch(value):
                    return False
                values[key] = value
        if provenance_hash_format is not None:
            if provenance_hash_format != "sha256-utf8-lf-v1":
                return False
            values["provenance_hash_format"] = provenance_hash_format
        self._update(metadata=values)
        return True

    def retrieval(
        self, *, method, top_k, score_name, results, model_id=None,
        model_revision=None, corpus_id=None, corpus_manifest_sha256=None,
        chunker_version=None, provenance_hash_format=None, index_id=None,
        index_manifest_sha256=None, parameters=None, result_count=None,
    ):
        """Record bounded ranked chunk references and scores, never query or chunk text."""
        if (not isinstance(method, str) or method not in _RETRIEVAL_METHODS
                or not isinstance(score_name, str) or score_name not in _SCORE_NAMES):
            return False
        if type(top_k) is not int or top_k < 1:
            return False
        try:
            rows = list(results)
        except TypeError:
            return False
        if len(rows) > min(top_k, 10):
            return False
        refs = []
        for rank, row in enumerate(rows, start=1):
            if not isinstance(row, (tuple, list)) or len(row) != 2:
                return False
            chunk_id, score = row
            if not _safe_identifier(chunk_id):
                return False
            if type(score) not in (int, float) or not isfinite(score):
                return False
            refs.append({"chunk_id": chunk_id, "rank": rank,
                         "score": score, "score_name": score_name})
        if result_count is None:
            result_count = len(rows)
        if type(result_count) is not int or result_count < len(rows):
            return False
        for key, value in {
            "model_id": model_id, "model_revision": model_revision,
            "corpus_id": corpus_id, "chunker_version": chunker_version,
            "index_id": index_id,
        }.items():
            if value is not None and not _safe_identifier(value):
                return False
        for key, value in {
            "corpus_manifest_sha256": corpus_manifest_sha256,
            "index_manifest_sha256": index_manifest_sha256,
        }.items():
            if value is not None and (not isinstance(value, str) or not _SHA256.fullmatch(value)):
                return False
        if provenance_hash_format is not None and provenance_hash_format != "sha256-utf8-lf-v1":
            return False
        if parameters is None:
            parameters = {}
        if not isinstance(parameters, dict) or not set(parameters) <= _RETRIEVAL_PARAMETERS:
            return False
        safe_parameters = {}
        for key, value in parameters.items():
            if type(value) in (bool, int):
                safe_parameters[key] = value
            elif type(value) is float and isfinite(value):
                safe_parameters[key] = value
            elif _safe_identifier(value):
                safe_parameters[key] = value
            else:
                return False
        config = {"method": method, "model_id": model_id,
                  "model_revision": model_revision, "top_k": top_k,
                  "score_name": score_name, "parameters": safe_parameters}
        config_sha = sha256(json.dumps(config, sort_keys=True, separators=(",", ":"),
                                   ensure_ascii=True).encode("utf-8")).hexdigest()
        metadata = {
            "retriever_method": method,
            "score_name": score_name,
            "top_k": top_k,
            "result_count": result_count,
            "retrieved_count": len(refs),
            "retrieval_config_id": f"{method}-v1",
            "retrieval_config_sha256": config_sha,
        }
        if provenance_hash_format is not None:
            metadata["provenance_hash_format"] = provenance_hash_format
        for key, value in {
            "retrieval_model_id": model_id,
            "retrieval_model_revision": model_revision,
            "corpus_id": corpus_id,
            "corpus_manifest_sha256": corpus_manifest_sha256,
            "chunker_version": chunker_version,
            "index_id": index_id,
            "index_manifest_sha256": index_manifest_sha256,
        }.items():
            if value is not None:
                metadata[key] = value
        metadata.update(safe_parameters)
        metadata["result_status"] = "success"
        self._update(metadata=metadata, output={"retrieved_refs": refs})
        return True

    def comparison_metadata(self, values):
        """Validate atomically; True means valid metadata, not a server receipt."""
        if not isinstance(values, dict):
            return False
        identifiers = {"prompt_version", "requested_model", "returned_model", "provider",
                       "finish_reason", "graph_version"}
        flags = {"neo4j_requested", "deep_agent_requested"}
        integers = {"max_tokens": 1, "retry_count": 0}
        safe = {}
        for key, value in values.items():
            if value is None:
                continue
            if key in identifiers:
                if not _safe_identifier(value):
                    return False
            elif key in flags:
                if type(value) is not bool:
                    return False
            elif key in integers:
                if type(value) is not int or value < integers[key]:
                    return False
            else:
                continue
            safe[key] = value
        self._update(metadata=safe)
        return True

    def metrics(
        self, *, http_status=None, result_count=None, route=None,
        memory_count=None, memory_characters=None,
    ):
        values = {
            k: v for k, v in {
                "http_status": http_status,
                "result_count": result_count,
                "memory_count": memory_count,
                "memory_characters": memory_characters,
            }.items()
                  if type(v) is int and v >= 0}
        if isinstance(route, str):
            values["route"] = route[:256]  # 등록된 route 패턴만 전달한다. 실제 URL은 전달하지 않는다.
        self._update(metadata=values)

    def generation_io(self, *, input_payload=_UNSET, output_payload=_UNSET):
        """Export generation content only after explicit deployment opt-in."""
        if not _generation_content_enabled():
            return False
        values = {}
        if input_payload is not _UNSET:
            values["input"] = input_payload
        if output_payload is not _UNSET:
            values["output"] = output_payload
        if not values:
            return False
        self._update(**values)
        return True

    def unread_citations(self, chunk_ids, *, read_count):
        """Record IDs only when a specialist cites evidence it did not read."""
        refs = sorted(chunk_id for chunk_id in chunk_ids if _safe_identifier(chunk_id))
        code = "G4_SUBAGENT_CITATION_NOT_READ"
        self._update(
            metadata={"failure_code": code},
            output={"failure_code": code, "read_chunk_count": read_count,
                    "unread_chunk_count": len(refs), "unread_chunk_refs": refs[:_MAX_TRACE_CITATIONS]},
            level="ERROR", status_message=code,
        )

    def tool_execution(
        self, *, call_index, result_status, chunk_id=None, rank=None,
        character_count=None, error_code=None,
    ):
        """Record safe read_candidate_chunk references and outcome, never its text."""
        if (type(call_index) is not int or call_index < 1
                or not isinstance(result_status, str)
                or result_status not in {"started", "success", "error"}):
            return False
        if chunk_id is not None and not _safe_identifier(chunk_id):
            chunk_id = None
        if rank is not None and (type(rank) is not int or rank < 1):
            return False
        if character_count is not None and (type(character_count) is not int or character_count < 0):
            return False
        if (error_code is not None
                and (not isinstance(error_code, str) or error_code not in _TOOL_ERROR_CODES)):
            error_code = "TOOL_EXECUTION_FAILED"
        tool_input = {"tool_name": "read_candidate_chunk", "call_index": call_index}
        for key, value in {"chunk_id": chunk_id, "rank": rank}.items():
            if value is not None:
                tool_input[key] = value
        tool_output = {"result_status": result_status}
        if character_count is not None:
            tool_output["character_count"] = character_count
        if error_code is not None:
            tool_output["error_code"] = error_code
        metadata = {
            "tool_name": "read_candidate_chunk",
            "tool_call_index": call_index,
            "result_status": result_status,
        }
        if chunk_id is not None:
            metadata["chunk_id"] = chunk_id
        if rank is not None:
            metadata["rank"] = rank
        if character_count is not None:
            metadata["character_count"] = character_count
        if error_code is not None:
            metadata["error_code"] = error_code
        if result_status == "error":
            self._update(metadata=metadata, input=tool_input, output=tool_output,
                         level="ERROR", status_message=error_code)
        else:
            self._update(metadata=metadata, input=tool_input, output=tool_output)
        return True

    def generation_metadata(
        self, *, provider=None, requested_model=None, returned_model=None,
        model_revision=None, prompt_name=None, prompt_version=None,
        prompt_template_sha256=None, temperature=None, max_tokens=None,
        attempt_index=None, retry_count=None, retry_delay_s=None,
        result_status=None, failure_stage=None, error_type=None,
        provider_http_status=None, usage_status=None, finish_reason=None,
        response_schema_sha256=None, content_capture=None,
        input_message_count=None, input_characters=None, output_characters=None,
    ):
        """Record allowlisted generation metadata without prompt or response content."""
        values = {}
        for key, value in {
            "provider": provider,
            "requested_model": requested_model,
            "returned_model": returned_model,
            "model_revision": model_revision,
            "prompt_name": prompt_name,
            "prompt_version": prompt_version,
            "finish_reason": finish_reason,
            "error_type": error_type,
        }.items():
            if value is not None:
                if not _safe_identifier(value):
                    return False
                values[key] = value
        if prompt_template_sha256 is not None:
            if not isinstance(prompt_template_sha256, str) or not _SHA256.fullmatch(prompt_template_sha256):
                return False
            values["prompt_template_sha256"] = prompt_template_sha256
        if response_schema_sha256 is not None:
            if not isinstance(response_schema_sha256, str) or not _SHA256.fullmatch(response_schema_sha256):
                return False
            values["response_schema_sha256"] = response_schema_sha256
        if content_capture is not None:
            if content_capture not in {"enabled", "disabled", "restricted"}:
                return False
            values["content_capture"] = content_capture
        for key, value in {"input_message_count": input_message_count,
                           "input_characters": input_characters,
                           "output_characters": output_characters}.items():
            if value is not None:
                if type(value) is not int or value < 0:
                    return False
                values[key] = value
        if result_status is not None:
            if not isinstance(result_status, str) or result_status not in _RESULT_STATUSES:
                return False
            values["result_status"] = result_status
        if failure_stage is not None:
            if not isinstance(failure_stage, str) or failure_stage not in _FAILURE_STAGES:
                return False
            values["failure_stage"] = failure_stage
        if usage_status is not None:
            if not isinstance(usage_status, str) or usage_status not in _USAGE_STATUSES:
                return False
            values["usage_status"] = usage_status
        if attempt_index is not None:
            if type(attempt_index) is not int or attempt_index < 1:
                return False
            values["attempt_index"] = attempt_index
        if retry_count is not None:
            if type(retry_count) is not int or retry_count < 0:
                return False
            values["retry_count"] = retry_count
        if max_tokens is not None:
            if type(max_tokens) is not int or max_tokens < 1:
                return False
            values["max_tokens"] = max_tokens
        if provider_http_status is not None:
            if type(provider_http_status) is not int or not 100 <= provider_http_status <= 599:
                return False
            values["provider_http_status"] = provider_http_status
        for key, value in {"temperature": temperature, "retry_delay_s": retry_delay_s}.items():
            if value is not None:
                if type(value) not in (int, float) or value < 0:
                    return False
                try:
                    if not isfinite(value):
                        return False
                except OverflowError:
                    return False
                values[key] = value
        if result_status == "error":
            self._update(metadata=values, level="ERROR", status_message=error_type)
        else:
            self._update(metadata=values)
        return True

    def usage(self, *, input_tokens=None, output_tokens=None, total_tokens=None, cost_usd=None):
        tokens = {k: v for k, v in {"input": input_tokens, "output": output_tokens,
                                  "total": total_tokens}.items() if v is not None}
        if any(type(v) is not int or v < 0 for v in tokens.values()):
            return False
        if cost_usd is not None:
            try:
                if type(cost_usd) not in (int, float) or cost_usd < 0 or not isfinite(cost_usd):
                    return False
            except OverflowError:
                return False
        self._update(usage_details=tokens or None,
                     cost_details={"total": cost_usd} if cost_usd is not None else None)
        return True

    def graph_node_result(
        self, *, node_name, result_status, node_status=None, failure_code=None,
        retrieval_attempts=None, rewrite_count=None, verification_retry_count=None,
        evidence_sufficient=None, verification_valid=None, deep_agent_status=None,
        deep_agent_attempts=None, deep_agent_skip_reason=None, citation_refs=None,
        multi_agent_status=None, multi_agent_attempts=None,
        multi_agent_llm_attempts=None, multi_agent_error_type=None,
        verification_reason=None, evidence_reason=None, draft_id=None, claim_citations=None,
        draft_claims=None, code_snippet=None, specialist_review=None, routing_decision=None,
        evidence_review=None,
    ):
        """Record a bounded graph-node outcome; never serialize node state."""
        if (not isinstance(node_name, str) or node_name not in _GRAPH_NODES
                or not isinstance(result_status, str)
                or result_status not in {"started", "success", "partial", "skipped"}):
            return False
        if (node_status is not None
                and (not isinstance(node_status, str) or node_status not in _GRAPH_STATUSES)):
            return False
        if (failure_code is not None
                and (not isinstance(failure_code, str) or failure_code not in _FAILURE_CODES)):
            failure_code = None
        counters = {
            "retrieval_attempts": retrieval_attempts, "rewrite_count": rewrite_count,
            "verification_retry_count": verification_retry_count,
            "deep_agent_attempts": deep_agent_attempts,
            "multi_agent_attempts": multi_agent_attempts,
            "multi_agent_llm_attempts": multi_agent_llm_attempts,
        }
        if any(value is not None and (type(value) is not int or value < 0)
               for value in counters.values()):
            return False
        if any(value is not None and type(value) is not bool
               for value in (evidence_sufficient, verification_valid)):
            return False
        if (deep_agent_status is not None
                and (not isinstance(deep_agent_status, str)
                     or deep_agent_status not in _DEEP_AGENT_STATUSES)):
            deep_agent_status = None
        if (deep_agent_skip_reason is not None
                and (not isinstance(deep_agent_skip_reason, str)
                     or deep_agent_skip_reason not in _DEEP_AGENT_SKIP_REASONS)):
            return False
        if multi_agent_status is not None and multi_agent_status not in _MULTI_AGENT_STATUSES:
            multi_agent_status = None
        if multi_agent_error_type is not None and multi_agent_error_type not in _MULTI_AGENT_ERRORS:
            multi_agent_error_type = None
        if citation_refs is not None:
            if (not isinstance(citation_refs, (list, tuple))
                    or any(not _safe_identifier(value) for value in citation_refs)):
                return False
        refs = list(citation_refs[:_MAX_TRACE_CITATIONS]) if citation_refs is not None else None
        summary = {"node_name": node_name, "result_status": result_status}
        if node_status is not None:
            summary["node_status"] = node_status
        if failure_code is not None:
            summary["failure_code"] = failure_code
        summary.update({key: value for key, value in counters.items() if value is not None})
        for key, value in {
            "evidence_sufficient": evidence_sufficient,
            "verification_valid": verification_valid,
            "deep_agent_status": deep_agent_status,
            "deep_agent_skip_reason": deep_agent_skip_reason,
            "multi_agent_status": multi_agent_status,
            "multi_agent_error_type": multi_agent_error_type,
        }.items():
            if value is not None:
                summary[key] = value
        if refs is not None:
            summary.update(citation_count=len(citation_refs), citation_refs=refs)
        if draft_id is not None:
            if not _safe_identifier(draft_id):
                return False
            summary["draft_id"] = draft_id
        if claim_citations is not None:
            if (not isinstance(claim_citations, list)
                    or any(not isinstance(ids, list) or any(not _safe_identifier(cid) for cid in ids)
                           for ids in claim_citations)):
                return False
            summary["claim_count"] = len(claim_citations)
        if verification_valid is not None:
            summary["decision_outcome"] = "accepted" if verification_valid else "rejected"
        details = {}
        if node_name == "verify_draft" and verification_valid is False:
            issues = self._verification_issues
            summary["verification_diagnostic_status"] = "recorded" if issues else "unavailable"
            if issues:
                details["verification_issues"] = issues
        review_capture = (
            not _content_suppressed.get()
            and os.getenv("LANGFUSE_CAPTURE_WORKFLOW_REVIEW", "0") == "1"
        )
        summary["workflow_review_capture"] = "enabled" if review_capture else "disabled"
        if routing_decision is not None:
            from backend.graph.workflow_contracts import TaskDecision
            try:
                decision = TaskDecision.model_validate(routing_decision)
            except (TypeError, ValueError):
                summary["routing_decision_status"] = "invalid"
            else:
                summary.update(routing_decision_status="validated", selected_task=decision.task,
                               routing_reason_characters=len(decision.reason))
                summary["routing_decision_sha256"] = sha256(
                    decision.model_dump_json().encode("utf-8")
                ).hexdigest()
                if review_capture:
                    details["routing_decision"] = decision.model_dump(mode="json")
        if node_name == "grade_evidence" and result_status != "started":
            summary["evidence_review_status"] = "not_provided"
            if evidence_review is not None:
                from backend.graph.workflow_contracts import EvidenceReview
                try:
                    decision = EvidenceReview.model_validate(evidence_review)
                    candidate_ids = {row.chunk_id for row in decision.chunk_reviews}
                    answerable_ids = decision.answerable_ids(candidate_ids)
                except (TypeError, ValueError):
                    summary["evidence_review_status"] = "invalid"
                else:
                    accepted = [row.chunk_id for row in decision.chunk_reviews if row.support != "none"]
                    forwarded = [row.chunk_id for row in decision.chunk_reviews
                                 if row.chunk_id in answerable_ids] if decision.sufficient else []
                    summary.update(evidence_review_status="validated",
                                   forwarded_chunk_count=len(forwarded),
                                   forwarded_chunk_refs=forwarded[:_MAX_TRACE_CITATIONS],
                                   reviewed_chunk_count=len(decision.chunk_reviews),
                                   accepted_chunk_count=len(accepted),
                                   excluded_chunk_count=len(decision.chunk_reviews) - len(accepted),
                                   accepted_chunk_refs=accepted[:_MAX_TRACE_CITATIONS])
                    summary["evidence_review_sha256"] = sha256(
                        decision.model_dump_json().encode("utf-8")
                    ).hexdigest()
                    if review_capture:
                        details["evidence_review"] = decision.model_dump(mode="json")
        if isinstance(code_snippet, str):
            summary.update(code_present=bool(code_snippet.strip()), code_characters=len(code_snippet),
                           code_sha256=sha256(code_snippet.encode("utf-8")).hexdigest())
        if isinstance(draft_claims, list) and all(isinstance(claim, dict)
                and isinstance(claim.get("text"), str) and len(claim["text"]) <= 1500
                and isinstance(claim.get("citation_ids"), list)
                and all(_safe_identifier(cid) for cid in claim["citation_ids"])
                for claim in draft_claims) and len(draft_claims) <= 8:
            snapshot = [{"text": claim["text"], "citation_ids": claim["citation_ids"][:8]}
                        for claim in draft_claims]
            summary["draft_sha256"] = sha256(json.dumps(snapshot, sort_keys=True,
                ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()
            if review_capture:
                details["draft_claims"] = snapshot
        for key, reason in {"verification_reason": verification_reason,
                            "evidence_reason": evidence_reason}.items():
            if isinstance(reason, str):
                summary[key + "_characters"] = len(reason)
                recorded = review_capture or _generation_content_enabled()
                summary[key + "_capture"] = "enabled" if recorded else "disabled"
                if recorded:
                    details[key] = reason[:1200]
        if claim_citations is not None:
            details["claim_citations"] = [ids[:_MAX_TRACE_CITATIONS]
                                          for ids in claim_citations[:_MAX_TRACE_CITATIONS]]
        if specialist_review is not None:
            from backend.graph.multi_agent_contracts import (
                RemediationRecheckReview, StandardEvidenceReview,
            )
            schema = {
                "g4_standard_evidence_agent": StandardEvidenceReview,
                "g4_remediation_recheck_agent": RemediationRecheckReview,
            }.get(node_name)
            if schema is None:
                return False
            try:
                snapshot = schema.model_validate(specialist_review).model_dump(mode="json")
            except (TypeError, ValueError):
                summary["specialist_review_status"] = "invalid"
            else:
                summary["specialist_review_status"] = "validated"
                summary["specialist_review_sha256"] = sha256(json.dumps(
                    snapshot, sort_keys=True, ensure_ascii=False, separators=(",", ":"),
                ).encode("utf-8")).hexdigest()
                review_refs = set()
                for key in ("applicable_requirements", "candidate_fixes", "retest_items"):
                    if key in snapshot:
                        summary[key + "_count"] = len(snapshot[key])
                        for item in snapshot[key]:
                            review_refs.update(item["evidence_chunk_ids"])
                summary.update(
                    unconfirmed_count=len(snapshot["unconfirmed"]),
                    specialist_review_citation_count=len(review_refs),
                    specialist_review_citation_refs=sorted(review_refs)[:_MAX_TRACE_CITATIONS],
                    specialist_review_refs_truncated=len(review_refs) > _MAX_TRACE_CITATIONS,
                )
                if "code_specific_analysis_available" in snapshot:
                    summary["code_specific_analysis_available"] = snapshot[
                        "code_specific_analysis_available"
                    ]
                if review_capture:
                    details["specialist_review"] = snapshot
        self._update(
            metadata={f"graph_{key}": value for key, value in summary.items()},
            input={"node_name": node_name}, output={**summary, **details},
        )
        return True

    def workflow_result(
        self, *, final_status, result_status, failure_code=None,
        retrieval_attempts=None, rewrite_count=None, verification_retry_count=None,
        deep_agent_status=None, deep_agent_attempts=None,
        multi_agent_status=None, multi_agent_attempts=None,
        multi_agent_error_type=None, citation_refs=None,
    ):
        """Record the final bounded workflow outcome, never the response or full state."""
        if (not isinstance(final_status, str) or final_status not in _WORKFLOW_STATUSES
                or not isinstance(result_status, str)
                or result_status not in {"started", "success", "partial", "error", "skipped"}):
            return False
        if (failure_code is not None
                and (not isinstance(failure_code, str) or failure_code not in _FAILURE_CODES)):
            failure_code = None
        counters = {
            "retrieval_attempts": retrieval_attempts, "rewrite_count": rewrite_count,
            "verification_retry_count": verification_retry_count,
            "deep_agent_attempts": deep_agent_attempts,
            "multi_agent_attempts": multi_agent_attempts,
        }
        if any(value is not None and (type(value) is not int or value < 0)
               for value in counters.values()):
            return False
        if (deep_agent_status is not None
                and (not isinstance(deep_agent_status, str)
                     or deep_agent_status not in _DEEP_AGENT_STATUSES)):
            deep_agent_status = None
        if (multi_agent_status is not None
                and (not isinstance(multi_agent_status, str)
                     or multi_agent_status not in _MULTI_AGENT_STATUSES)):
            multi_agent_status = None
        if (multi_agent_error_type is not None
                and (not isinstance(multi_agent_error_type, str)
                     or multi_agent_error_type not in _MULTI_AGENT_ERRORS)):
            multi_agent_error_type = None
        if citation_refs is not None:
            if (not isinstance(citation_refs, (list, tuple))
                    or any(not _safe_identifier(value) for value in citation_refs)):
                return False
        refs = list(citation_refs[:_MAX_TRACE_CITATIONS]) if citation_refs is not None else None
        summary = {"final_status": final_status, "result_status": result_status}
        if failure_code is not None:
            summary["failure_code"] = failure_code
        summary.update({key: value for key, value in counters.items() if value is not None})
        if deep_agent_status is not None:
            summary["deep_agent_status"] = deep_agent_status
        if multi_agent_status is not None:
            summary["multi_agent_status"] = multi_agent_status
        if multi_agent_error_type is not None:
            summary["multi_agent_error_type"] = multi_agent_error_type
        if refs is not None:
            summary.update(citation_count=len(citation_refs), citation_refs=refs)
        self._update(
            metadata={f"workflow_{key}": value for key, value in summary.items()},
            output={"workflow_summary": summary},
        )
        return True

    def end(self):
        """End a manually managed SDK observation; tracing errors never escape."""
        try:
            if self._span is None:
                return False
            self._span.end()
            return True
        except Exception:
            return False


@contextmanager
def observe(name, *, kind="span", model=None, parent=None):
    token = _depth.set(_depth.get() + 1)
    active_token, otel_token = None, None
    handle, context = Observation(), None
    try:
        client = get_client()
        if client is not None:
            try:
                from opentelemetry.context import Context, attach, detach
                active_parent = (
                    parent if parent is not None and parent.trace_id and parent.id
                    else _active.get()
                )
                if active_parent is None:
                    otel_token = attach(Context())
                trace = (
                    {"trace_id": active_parent.trace_id, "parent_span_id": active_parent.id}
                    if active_parent is not None else None
                )
                candidate = client.start_as_current_observation(
                    name=name, as_type=kind, model=model, trace_context=trace)
                handle = Observation(candidate.__enter__())
                links = {key: value for key, value in getattr(active_parent, "_metadata", {}).items()
                         if key in _TRACE_LINK_KEYS}
                if links:
                    handle.trace_metadata(**links)
                context = candidate
                active_token = _active.set(handle)
            except Exception:
                pass
        try:
            yield handle
        except BaseException as error:
            error_type = type(error).__name__
            is_graph_interrupt = (
                error_type == "GraphInterrupt"
                and type(error).__module__.startswith("langgraph.")
            )
            if is_graph_interrupt:
                node_name = handle._metadata.get("graph_node_name")
                summary = {"result_status": "partial", "control_flow": "interrupt"}
                if node_name in _GRAPH_NODES:
                    summary["graph_node_name"] = node_name
                    summary["graph_result_status"] = "partial"
                if node_name == "approval_interrupt":
                    summary["graph_node_status"] = "pending_approval"
                handle._update(
                    metadata=summary,
                    output={
                        "node_name": node_name,
                        "result_status": "partial",
                        "control_flow": "interrupt",
                        **({"node_status": "pending_approval"}
                           if node_name == "approval_interrupt" else {}),
                    },
                )
            else:
                node_name = handle._metadata.get("graph_node_name")
                metadata = {"result_status": "error", "error_type": error_type}
                if node_name in _GRAPH_NODES:
                    metadata["graph_result_status"] = "error"
                handle._update(level="ERROR", status_message=error_type,
                               metadata=metadata)
                if node_name in _GRAPH_NODES:
                    handle._update(output={
                        "node_name": node_name,
                        "result_status": "error",
                        "error_type": error_type,
                    })
            raise
    finally:
        if active_token is not None:
            _active.reset(active_token)
        if context is not None:
            try:
                context.__exit__(None, None, None)  # 예외 원문을 SDK에 자동 기록하지 않는다.
            except Exception:
                pass
        if otel_token is not None:
            detach(otel_token)
        _depth.reset(token)


def start_observation(name, *, kind="span", model=None, parent=None):
    """Start an observation that can be ended from a later callback."""
    if not isinstance(name, str) or not name.startswith("proj3."):
        return Observation()
    try:
        client = get_client()
        if client is None:
            return Observation()
        if parent is None:
            parent = current_observation()
        trace_context = None
        if parent is not None and parent.trace_id and parent.id:
            trace_context = {"trace_id": parent.trace_id, "parent_span_id": parent.id}
        span = client.start_observation(
            name=name, as_type=kind, model=model, trace_context=trace_context,
        )
        handle = Observation(span)
        links = {key: value for key, value in getattr(parent, "_metadata", {}).items()
                 if key in _TRACE_LINK_KEYS}
        if links:
            handle.trace_metadata(**links)
        return handle
    except Exception:
        return Observation()


def record_output_failure(schema, error, *, origin):
    """Keep schema/field/type evidence before callers replace exceptions with codes."""
    try:
        from pydantic import ValidationError
        definition = schema.model_json_schema() if schema is not None else {}
        fields = set()
        def collect(value):
            if isinstance(value, dict):
                fields.update(value.get("properties", {}))
                for child in value.values():
                    collect(child)
            elif isinstance(value, list):
                for child in value:
                    collect(child)
        collect(definition)
        if not _safe_identifier(origin):
            return False
        chain, issues, seen = [], [], set()
        current, source = error, None
        while isinstance(current, Exception) and id(current) not in seen:
            seen.add(id(current))
            # A lower boundary already recorded the original exception.
            if getattr(current, "_proj3_output_recorded", False):
                return True
            chain.append(type(current).__name__)
            frame = current.__traceback__
            while frame is not None:
                filename = frame.tb_frame.f_code.co_filename.replace("\\", "/")
                if "/backend/" in filename:
                    source = "backend/" + filename.split("/backend/", 1)[1] + ":" + str(frame.tb_lineno)
                frame = frame.tb_next
            if isinstance(current, ValidationError):
                for issue in current.errors(include_context=True, include_url=False):
                    location = [part if type(part) is int or part in fields else "<unknown-field>"
                                for part in issue["loc"]]
                    code = issue["type"]
                    kind = type(issue.get("input")).__name__
                    item = {"field_path": location,
                            "error_code": code if _safe_identifier(code) else "validation_error",
                            "actual_type": kind if kind in {"str", "int", "float", "bool", "list", "dict", "NoneType"} else "object"}
                    position = re.search(r"line (\d+) column (\d+)", issue.get("msg", ""))
                    if position:
                        item.update(json_line=int(position[1]), json_column=int(position[2]))
                    context = issue.get("ctx", {})
                    invariant = context.get("error")
                    if isinstance(invariant, ValueError) and str(invariant) in _MULTI_AGENT_ERRORS:
                        item["invariant_code"] = str(invariant)
                    constraints = {key: value for key, value in context.items()
                                   if key in {"max_length", "min_length", "actual_length", "ge", "le", "gt", "lt"}
                                   and type(value) in (int, float) and isfinite(value)}
                    if constraints:
                        item["constraints"] = constraints
                    issues.append(item)
            current = current.__cause__ or current.__context__
        detail = {"origin": origin, "source_location": source,
                  "exception_chain": chain, "schema_name": schema.__name__ if schema else None,
                  "schema_sha256": sha256(json.dumps(definition, sort_keys=True).encode()).hexdigest(),
                  "expected_fields": sorted(fields), "issues": issues[:64],
                  "issue_count": len(issues), "omitted_issue_count": max(0, len(issues) - 64),
                  "raw_content_recorded": False}
        with observe("proj3.validation.output") as span:
            span._update(level="ERROR", status_message="OUTPUT_VALIDATION_FAILED",
                         output={"output_diagnostic": detail})
        error._proj3_output_recorded = True
        return True
    except Exception:
        return False


def flush_observations(timeout=3.0):
    """동시 전송 작업은 하나. 호출자의 대기는 최대 3초, SDK 전송은 이후에도 계속될 수 있다."""
    global _pending
    client = get_client()
    if client is None:
        return False
    with _flush_lock:
        if _pending is None or _pending[0].is_set():
            done, result = Event(), []
            def send():
                try:
                    client.flush()
                    result.append(True)
                except Exception:
                    result.append(False)
                finally:
                    done.set()
            _pending = done, result
            try:
                Thread(target=send, daemon=True).start()
            except Exception:
                _pending = None
                return False
        done, result = _pending
    return done.wait(min(max(timeout, 0), 3)) and result == [True]


def traced(name, *, kind="span", model=None):
    """동기 함수용. 입력/출력 본문은 저장하지 않고 list 결과 건수만 기록한다."""
    def decorate(function):
        @wraps(function)
        def wrapped(*args, **kwargs):
            outer = _depth.get() == 0
            try:
                with observe(name, kind=kind, model=model) as span:
                    if outer:
                        commit, dirty = runtime_git_provenance() if span._span is not None else (None, None)
                        span.trace_metadata(
                            run_id=uuid4().hex,
                            experiment_id="runtime-retrieval",
                            condition_id="service-retrieval",
                            phase="retrieval_baseline",
                            started_at_utc=datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                            environment=_environment_name(),
                            git_commit=commit,
                            git_dirty=dirty,
                            provenance_complete=False,
                            is_official_evaluation=False,
                        )
                    result = function(*args, **kwargs)
                    if isinstance(result, list):
                        span.metrics(result_count=len(result))
                    return result
            finally:
                if outer:
                    flush_observations()
        return wrapped
    return decorate


def current_observation():
    """Return the current safe observation handle; no-op when tracing is disabled."""
    return _active.get() or Observation()


@contextmanager
def trace_attributes(*, user_id=None, session_id=None):
    """Propagate raw authenticated user/session IDs to the active Langfuse trace."""
    values = {}
    for key, value in {"user_id": user_id, "session_id": session_id}.items():
        # Langfuse trace attributes require short US-ASCII identifiers. Do not
        # transform an identity value; omit unsupported values without affecting work.
        if isinstance(value, str) and 0 < len(value) <= 200 and value.isascii():
            values[key] = value

    manager = None
    if values and get_client() is not None:
        try:
            from langfuse import propagate_attributes
            manager = propagate_attributes(**values)
            manager.__enter__()
        except Exception:
            manager = None

    try:
        yield
    except BaseException as error:
        if manager is not None:
            try:
                manager.__exit__(type(error), error, error.__traceback__)
            except Exception:
                pass
        raise
    else:
        if manager is not None:
            try:
                manager.__exit__(None, None, None)
            except Exception:
                pass


def create_evaluation_score(
    *, trace_id, name, value, run_id, query_id, dataset_sha256, retrieval_method,
):
    """Queue a bounded retrieval metric as a numeric score linked to its query trace."""
    if (not _safe_identifier(trace_id) or name not in _EVAL_SCORE_NAMES
            or type(value) not in (int, float) or not isfinite(value)
            or not 0 <= value <= 1 or not _safe_identifier(run_id)
            or not _safe_identifier(query_id) or not _SHA256.fullmatch(str(dataset_sha256))
            or retrieval_method not in _RETRIEVAL_METHODS
            or name.split("_", 1)[0] != retrieval_method):
        return False
    client = get_client()
    if client is None:
        return False
    try:
        client.create_score(
            trace_id=trace_id,
            name=name,
            value=float(value),
            data_type="NUMERIC",
            environment=_environment_name(),
            metadata={
                "run_id": run_id,
                "query_id": query_id,
                "dataset_sha256": dataset_sha256,
                "evaluator_version": "retrieval-metrics-v1",
                "retrieval_method": retrieval_method,
            },
        )
        return True
    except Exception:
        return False


def has_active_observation():
    """Whether the current execution is inside this module's observation context."""
    return _depth.get() > 0
