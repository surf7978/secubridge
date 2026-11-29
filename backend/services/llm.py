"""LLM 호출은 이 파일 하나로 모읍니다.

그래프 노드나 라우터가 openai를 직접 import하지 않게 하세요.
여기서 책임지는 것:
  - 데모 모드: DEMO_MODE=1이면 키 없이 manifest·입력 해시가 일치하는 구조화 기록을 재생합니다 (G2).
    기록에 없는 질문은 공급자 호출 없이 검색 근거 문장을 그대로 인용하는 추출형 답변으로 처리합니다.
    작은 로컬 모델(1.5B~3B급)은 "[청크 id]" 같은 인용 형식을 지키지 못하므로 데모 모드의 주력으로 권하지 않습니다.
  - Langfuse 트레이스: 모델 요청별 실제 입력·반환 메시지와 재시도 대기 구간을 observation으로 기록합니다.
  - 출력 계약 검증(Pydantic), 실패 시 재시도와 폴백. 재시도에는 반드시 상한을 둡니다.
    키는 조당 하나이고 한도가 있습니다(조당 30달러).

현재 구현은 OpenRouter 직접 호출과 LangChain ChatModel 어댑터, 요청 시도·사용량 예산을 제공한다.
`complete()`의 요청별 generation과 재시도 대기, LangChain ChatModel callback의 요청별 generation은 Langfuse에 기록한다.
데모 모드는 코퍼스 manifest와 요청 입력 해시가 일치하는 구조화 기록만 재생하고, 나머지는 호출 측의 결정적 추출형 폴백으로 처리한다.
"""
import json
import logging
import os
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from functools import lru_cache
from hashlib import sha256
from math import isfinite
from pathlib import Path
from threading import RLock
from urllib.parse import urlsplit
from uuid import uuid4

DEMO_MODE = os.getenv("DEMO_MODE", "1") == "1"
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
MAX_RETRIES = 2  # 일시 오류(연결·429·5xx·타임아웃)만 다시 시도한다. 총 시도는 최대 3회
DEMO_RECORDINGS_PATH = Path(__file__).resolve().parents[2] / "data" / "demo_recordings.jsonl"
DEMO_REPLAY_STAGES = frozenset({
    "evidence", "rewrite", "map_standard", "fix_plan", "recheck_items", "verify",
    "g4_standard_evidence", "g4_remediation_recheck",
})


def generation_provider() -> str:
    return os.getenv("SECU_LLM_PROVIDER", "openrouter").strip().lower()


def generation_config_error() -> str | None:
    provider = generation_provider()
    if provider == "openrouter":
        required = ("OPENROUTER_CHAT_MODEL", "OPENROUTER_API_KEY")
    elif provider == "modal":
        required = ("MODAL_CHAT_MODEL", "MODAL_LLM_BASE_URL", "MODAL_LLM_API_KEY")
    else:
        return "SECU_LLM_PROVIDER"
    for name in required:
        if not os.getenv(name, "").strip():
            return name
    if provider == "modal":
        try:
            url = urlsplit(os.environ["MODAL_LLM_BASE_URL"].strip())
        except ValueError:
            return "MODAL_LLM_BASE_URL"
        if (url.scheme != "https" or not url.hostname or url.username
                or url.query or url.fragment or url.path.rstrip("/") != "/v1"):
            return "MODAL_LLM_BASE_URL"
    return None


def _modal_chat_body() -> dict:
    return {"chat_template_kwargs": {"enable_thinking": False}}


def wait_for_modal_model(timeout: float = 290.0) -> float:
    """Start the private model before sending short provider requests from a worker."""
    from urllib.request import Request, urlopen

    missing = generation_config_error()
    if generation_provider() != "modal" or missing:
        raise RuntimeError("MODAL_MODEL_NOT_CONFIGURED")
    health_url = os.environ["MODAL_LLM_BASE_URL"].strip().rstrip("/").removesuffix("/v1") + "/health"
    request = Request(health_url, headers={"Authorization": f"Bearer {os.environ['MODAL_LLM_API_KEY'].strip()}"})
    started = time.monotonic()
    with urlopen(request, timeout=timeout) as response:
        if response.status != 200:
            raise RuntimeError("MODAL_MODEL_UNHEALTHY")
    return round(time.monotonic() - started, 1)


def is_modal_model_call_failure(error: BaseException) -> bool:
    """Distinguish provider transport failures from graph and output validation errors."""
    from urllib.error import URLError

    from openai import APIConnectionError, APIStatusError

    for _ in range(5):
        if isinstance(error, (APIConnectionError, APIStatusError, TimeoutError, URLError)):
            return True
        error = error.__cause__ or error.__context__
        if error is None:
            break
    return False


def demo_recording_key(
    stage: str, request_context: dict, payload: dict,
) -> str:
    """Hash the exact structured input without storing questions or source text."""
    if stage not in DEMO_REPLAY_STAGES:
        raise ValueError("DEMO_REPLAY_STAGE_INVALID")
    identity = {
        "stage": stage,
        "task": request_context.get("task"),
        "question": request_context.get("question"),
        "code_snippet": request_context.get("code_snippet"),
        "retrieval_hash": request_context.get("retrieval_hash"),
        "payload": payload,
    }
    canonical = json.dumps(
        identity, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    ).encode("utf-8")
    return sha256(canonical).hexdigest()


def _manifest_sha256() -> str | None:
    try:
        from backend.services.artifact_identity import sha256_utf8_lf
        manifest = Path(__file__).resolve().parents[2] / "data" / "manifest.jsonl"
        return sha256_utf8_lf(manifest)
    except (OSError, UnicodeError):
        return None


@lru_cache(maxsize=4)
def _load_demo_recordings(path: str, mtime_ns: int, size: int):
    if size > 2_000_000:
        return "invalid", {}
    entries = {}
    try:
        with Path(path).open(encoding="utf-8") as stream:
            for line in stream:
                if not line.strip():
                    continue
                row = json.loads(line)
                if not isinstance(row, dict):
                    return "invalid", {}
                request_hash, stage, output = (
                    row.get("request_sha256"), row.get("stage"), row.get("output")
                )
                manifest_hash = row.get("corpus_manifest_sha256")
                if (
                    not isinstance(request_hash, str) or len(request_hash) != 64
                    or any(character not in "0123456789abcdef" for character in request_hash)
                    or not isinstance(stage, str) or stage not in DEMO_REPLAY_STAGES
                    or not isinstance(output, dict)
                    or not isinstance(row.get("recorded_at"), str)
                    or not isinstance(row.get("source_model"), str)
                    or not isinstance(manifest_hash, str) or len(manifest_hash) != 64
                    or any(character not in "0123456789abcdef" for character in manifest_hash)
                ):
                    return "invalid", {}
                if request_hash in entries:
                    return "invalid", {}
                entries[request_hash] = row
    except (OSError, UnicodeError, json.JSONDecodeError):
        return "invalid", {}
    return ("ready", entries) if entries else ("missing", {})


def clear_demo_recording_cache() -> None:
    _load_demo_recordings.cache_clear()


def _demo_recording_store():
    try:
        stamp = DEMO_RECORDINGS_PATH.stat()
    except OSError:
        return "missing", {}
    return _load_demo_recordings(
        str(DEMO_RECORDINGS_PATH.resolve()), stamp.st_mtime_ns, stamp.st_size,
    )


def demo_recordings_status() -> str:
    status, entries = _demo_recording_store()
    if status != "ready":
        return status
    manifest = _manifest_sha256()
    if manifest is None or any(
        row.get("corpus_manifest_sha256") != manifest for row in entries.values()
    ):
        return "stale"
    return "ready"


def replay_demo_output(stage: str, request_context: dict, payload: dict):
    """Return a current-corpus structured output, or None to trigger safe fallback."""
    key = demo_recording_key(stage, request_context, payload)
    status, entries = _demo_recording_store()
    if status == "invalid":
        logging.getLogger(__name__).warning("DEMO_RECORDINGS_INVALID")
        return None
    if status != "ready":
        return None
    row = entries.get(key)
    if row is None:
        return None
    manifest = _manifest_sha256()
    if manifest is None or row.get("corpus_manifest_sha256") != manifest:
        logging.getLogger(__name__).warning("DEMO_RECORDING_CORPUS_MISMATCH")
        return None
    if row.get("stage") != stage:
        return None
    return row["output"]


def make_demo_recording(
    stage: str, request_context: dict, payload: dict, output: dict,
    *, source_model: str, recorded_at: str | None = None,
) -> dict:
    manifest = _manifest_sha256()
    if manifest is None:
        raise RuntimeError("DEMO_CORPUS_MANIFEST_UNAVAILABLE")
    if not isinstance(output, dict):
        raise ValueError("DEMO_RECORDING_OUTPUT_INVALID")
    return {
        "request_sha256": demo_recording_key(stage, request_context, payload),
        "stage": stage,
        "output": output,
        "recorded_at": recorded_at or datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source_model": source_model,
        "corpus_manifest_sha256": manifest,
    }


class LLMCallBudgetExceeded(RuntimeError):
    """현재 모델 실행의 공급자 요청 상한을 소진했다."""

    code = "LLM_CALL_BUDGET_EXCEEDED"

    def __init__(self, max_attempts: int):
        self.max_attempts = max_attempts
        super().__init__(self.code)


@dataclass
class LLMRequestRecord:
    request_id: str
    attempt_index: int
    model: str | None
    status: str = "started"
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None
    cost_usd: float | None = None
    latency_s: float | None = None
    error_type: str | None = None
    _started_at: float = field(default_factory=time.perf_counter, repr=False)


class LLMRunUsage:
    """한 workflow 실행의 모델 요청 시도·사용량을 모으는 thread-safe 예산."""

    def __init__(self, *, max_attempts: int = 3):
        if type(max_attempts) is not int or max_attempts < 1:
            raise ValueError("POSITIVE_LLM_ATTEMPT_LIMIT_REQUIRED")
        self.max_attempts = max_attempts
        self._records: dict[str, LLMRequestRecord] = {}
        self._lock = RLock()

    def begin(self, *, model: str | None, request_id: str | None = None) -> str:
        key = request_id or uuid4().hex
        with self._lock:
            if key in self._records:
                raise ValueError("LLM_REQUEST_ID_DUPLICATE")
            if len(self._records) >= self.max_attempts:
                raise LLMCallBudgetExceeded(self.max_attempts)
            self._records[key] = LLMRequestRecord(
                request_id=key,
                attempt_index=len(self._records) + 1,
                model=model,
            )
        return key

    def ensure_available(self) -> None:
        """Fail before a provider call, since callback errors may be swallowed by clients."""
        with self._lock:
            if len(self._records) >= self.max_attempts:
                raise LLMCallBudgetExceeded(self.max_attempts)

    def finish(
        self,
        request_id: str,
        *,
        success: bool,
        model: str | None = None,
        prompt_tokens: int | None = None,
        completion_tokens: int | None = None,
        total_tokens: int | None = None,
        cost_usd: int | float | None = None,
        error: BaseException | None = None,
    ) -> bool:
        with self._lock:
            record = self._records.get(request_id)
            if record is None or record.status != "started":
                return False
            record.latency_s = max(0.0, time.perf_counter() - record._started_at)
            if model:
                record.model = model
            record.status = "success" if success else "error"
            record.prompt_tokens = _nonnegative_int(prompt_tokens)
            record.completion_tokens = _nonnegative_int(completion_tokens)
            record.total_tokens = _nonnegative_int(total_tokens)
            record.cost_usd = _nonnegative_cost(cost_usd)
            # Provider exception text may contain request data. Keep the class only.
            record.error_type = type(error).__name__ if error is not None else None
            return True

    def callback_handler(
        self, *, model: str | None = None, phase: str = "generation_smoke",
        trace: bool = True, capture_content: bool = True,
        prompt_name: str | None = None, prompt_template_sha256: str | None = None,
        response_schema_sha256: str | None = None,
    ):
        """Count each ChatModel request and optionally own its generation trace."""
        from langchain_core.callbacks import BaseCallbackHandler
        from backend.services.langfuse_service import (
            current_observation,
            flush_observations,
            start_observation,
        )

        usage = self
        inherited_parent = current_observation() if trace else None
        observations = {}
        observation_lock = RLock()

        def active_parent():
            current = current_observation()
            return current if current.trace_id and current.id else inherited_parent

        def close_observation(request_id, *, values=None, error=None, output_payload=None):
            with observation_lock:
                entry = observations.pop(request_id, None)
            if entry is None:
                return
            observation, requested_model, attempt_index, has_parent = entry
            values = values or {}
            if error is None:
                if observation.id and capture_content:
                    observation.generation_io(output_payload=output_payload)
                prompt_tokens = _nonnegative_int(values.get("prompt_tokens"))
                completion_tokens = _nonnegative_int(values.get("completion_tokens"))
                total_tokens = _nonnegative_int(values.get("total_tokens"))
                cost_usd = _nonnegative_cost(values.get("cost_usd"))
                observation.usage(
                    input_tokens=prompt_tokens,
                    output_tokens=completion_tokens,
                    total_tokens=total_tokens,
                    cost_usd=cost_usd,
                )
                observation.generation_metadata(
                    provider=generation_provider(),
                    requested_model=requested_model,
                    returned_model=values.get("model"),
                    attempt_index=attempt_index,
                    retry_count=0,
                    result_status="success",
                    usage_status=_usage_status(
                        prompt_tokens, completion_tokens, total_tokens, cost_usd,
                    ),
                    finish_reason=values.get("finish_reason"),
                    output_characters=(len(json.dumps(output_payload, ensure_ascii=False))
                                       if output_payload is not None else None),
                )
            else:
                observation.generation_metadata(
                    provider=generation_provider(),
                    requested_model=requested_model,
                    attempt_index=attempt_index,
                    retry_count=0,
                    result_status="error",
                    failure_stage="provider_request",
                    error_type=type(error).__name__,
                    provider_http_status=_provider_http_status(error),
                    usage_status="missing",
                )
            observation.end()
            if not has_parent:
                flush_observations(timeout=0)

        class RunUsageCallback(BaseCallbackHandler):
            # Make a budget exception stop the model call instead of being swallowed.
            raise_error = True

            def on_chat_model_start(self, serialized, messages, *, run_id, **kwargs):
                request_id = str(run_id)
                requested_model = _serialized_model(serialized) or model
                usage.begin(model=requested_model, request_id=request_id)
                attempt_index = next(
                    row["attempt_index"] for row in usage.snapshot()["requests"]
                    if row["request_id"] == request_id
                )
                if not trace:
                    return
                parent = active_parent()
                has_parent = bool(parent.trace_id and parent.id)
                observation = start_observation(
                    "proj3.llm.chat_model.attempt", kind="generation",
                    model=requested_model, parent=parent if has_parent else None,
                )
                if not has_parent:
                    _record_root_trace_metadata(observation, phase=phase)
                parameters = _serialized_parameters(serialized)
                input_payload = _langchain_input_payload(messages, serialized, kwargs)
                observation.generation_metadata(
                    provider=generation_provider(),
                    requested_model=requested_model,
                    attempt_index=attempt_index,
                    retry_count=0,
                    result_status="started",
                    prompt_name=prompt_name, prompt_template_sha256=prompt_template_sha256,
                    response_schema_sha256=response_schema_sha256,
                    content_capture=("restricted" if not capture_content else "enabled"
                                     if os.getenv("LANGFUSE_CAPTURE_GENERATION_CONTENT", "0") == "1"
                                     else "disabled"),
                    input_message_count=sum(len(batch) for batch in messages),
                    input_characters=len(json.dumps(input_payload, ensure_ascii=False)),
                    temperature=parameters.get("temperature"),
                    max_tokens=parameters.get("max_tokens"),
                )
                if observation.id and capture_content:
                    observation.generation_io(
                        input_payload=input_payload,
                    )
                with observation_lock:
                    observations[request_id] = (
                        observation, requested_model, attempt_index, has_parent,
                    )

            def on_llm_end(self, response, *, run_id, **kwargs):
                values = _langchain_usage(response)
                usage.finish(
                    str(run_id), success=True,
                    model=values.get("model") or model,
                    prompt_tokens=values.get("prompt_tokens"),
                    completion_tokens=values.get("completion_tokens"),
                    total_tokens=values.get("total_tokens"),
                    cost_usd=values.get("cost_usd"),
                )
                close_observation(
                    str(run_id), values=values,
                    output_payload=_langchain_output_payload(response),
                )

            def on_llm_error(self, error, *, run_id, **kwargs):
                usage.finish(str(run_id), success=False, error=error)
                close_observation(str(run_id), error=error)

        return RunUsageCallback()

    def snapshot(self) -> dict:
        """Return allowlisted usage data; no prompts, outputs, or exception messages."""
        with self._lock:
            exported = [
                {
                    "request_id": row.request_id,
                    "attempt_index": row.attempt_index,
                    "model": row.model,
                    "status": row.status,
                    "prompt_tokens": row.prompt_tokens,
                    "completion_tokens": row.completion_tokens,
                    "total_tokens": row.total_tokens,
                    "cost_usd": row.cost_usd,
                    "latency_s": row.latency_s,
                    "error_type": row.error_type,
                }
                for row in self._records.values()
            ]

        def complete_total(attribute: str):
            values = [row[attribute] for row in exported]
            if not values or any(value is None for value in values):
                return None
            total = sum(values)
            return _nonnegative_cost(total) if attribute == "cost_usd" else total

        input_tokens = complete_total("prompt_tokens")
        output_tokens = complete_total("completion_tokens")
        total_tokens = complete_total("total_tokens")
        cost_usd = complete_total("cost_usd")
        latency_values = [row["latency_s"] for row in exported]
        successful = sum(row["status"] == "success" for row in exported)
        failed = sum(row["status"] == "error" for row in exported)
        all_usage_known = bool(exported) and all(
            row["prompt_tokens"] is not None
            and row["completion_tokens"] is not None
            and row["total_tokens"] is not None
            for row in exported
        )
        usage_status = "missing" if not exported else (
            "complete" if all_usage_known and cost_usd is not None else "partial"
        )
        return {
            "max_attempts": self.max_attempts,
            "attempts": len(exported),
            "successful_requests": successful,
            "failed_requests": failed,
            "prompt_tokens": input_tokens,
            "completion_tokens": output_tokens,
            "total_tokens": total_tokens,
            "cost_usd": cost_usd,
            "cost_source": "provider" if cost_usd is not None else None,
            "usage_status": usage_status,
            "latency_s": sum(latency_values) if latency_values and all(
                value is not None for value in latency_values
            ) else None,
            "requests": exported,
        }


def _nonnegative_int(value) -> int | None:
    return value if type(value) is int and value >= 0 else None


def _nonnegative_cost(value) -> float | None:
    if type(value) not in (int, float) or value < 0:
        return None
    try:
        normalized = float(value)
    except (OverflowError, ValueError):
        return None
    return normalized if isfinite(normalized) else None


def _serialized_model(serialized) -> str | None:
    if not isinstance(serialized, dict):
        return None
    kwargs = serialized.get("kwargs")
    if not isinstance(kwargs, dict):
        return None
    model = kwargs.get("model_name") or kwargs.get("model")
    return model if isinstance(model, str) and model else None


def _serialized_parameters(serialized) -> dict:
    if not isinstance(serialized, dict):
        return {}
    kwargs = serialized.get("kwargs")
    if not isinstance(kwargs, dict):
        return {}
    max_tokens = kwargs.get("max_tokens")
    if max_tokens is None:
        max_tokens = kwargs.get("max_completion_tokens")
    return {
        "temperature": kwargs.get("temperature"),
        "max_tokens": max_tokens,
    }


def _provider_http_status(error) -> int | None:
    try:
        status = getattr(error, "status_code", None)
    except Exception:
        return None
    return status if type(status) is int and 100 <= status <= 599 else None


def _usage_status(prompt_tokens, completion_tokens, total_tokens, cost_usd) -> str:
    values = (prompt_tokens, completion_tokens, total_tokens, cost_usd)
    if all(value is None for value in values):
        return "missing"
    return "complete" if all(value is not None for value in values) else "partial"


_HIDDEN_REASONING_FIELDS = {
    "reasoning", "reasoning_content", "reasoning_details", "chain_of_thought",
}
_LANGCHAIN_TRACE_OPTION_FIELDS = {
    "model", "model_name", "temperature", "max_tokens", "max_completion_tokens",
    "top_p", "n", "stop", "seed", "presence_penalty", "frequency_penalty",
    "logprobs", "top_logprobs", "logit_bias", "tools", "tool_choice",
    "functions", "function_call", "response_format", "parallel_tool_calls",
    "reasoning_effort", "reasoning", "extra_body",
    "ls_structured_output_format", "structured_output_format",
}


def _json_ready_trace_value(value):
    """Convert callback payload pieces to JSON-compatible values without repr dumps."""
    from collections.abc import Mapping

    if value is None or type(value) in (str, int, float, bool):
        return value
    if isinstance(value, Mapping):
        return {str(key): _json_ready_trace_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_ready_trace_value(item) for item in value]
    if isinstance(value, type) and hasattr(value, "model_json_schema"):
        try:
            return _json_ready_trace_value(value.model_json_schema())
        except Exception:
            pass
    if hasattr(value, "model_dump"):
        try:
            return _json_ready_trace_value(value.model_dump(mode="json", exclude_none=False))
        except Exception:
            pass
    if hasattr(value, "value") and type(value.value) in (str, int, float, bool):
        return value.value
    return {"serialization_type": type(value).__name__}


def _without_hidden_reasoning(value):
    """Remove provider fields dedicated to hidden reasoning, preserving visible output."""
    from collections.abc import Mapping

    if isinstance(value, Mapping):
        return {
            key: _without_hidden_reasoning(item)
            for key, item in value.items()
            if str(key).lower() not in _HIDDEN_REASONING_FIELDS
        }
    if isinstance(value, (list, tuple)):
        return [_without_hidden_reasoning(item) for item in value]
    return value


def _provider_message_payload(message):
    """Convert a provider response message to JSON-shaped visible output."""
    try:
        if hasattr(message, "model_dump"):
            value = message.model_dump(mode="json", exclude_none=False)
        elif isinstance(message, dict):
            value = message
        else:
            value = {
                key: getattr(message, key)
                for key in ("role", "content", "refusal", "tool_calls", "function_call")
                if hasattr(message, key)
            }
        return _without_hidden_reasoning(_json_ready_trace_value(value))
    except Exception as error:
        return {"serialization_error": type(error).__name__}


def _openai_chat_output(response):
    """Return every visible choice message from an OpenAI-compatible response."""
    try:
        choices = getattr(response, "choices", None) or []
        return [
            {
                "message": _provider_message_payload(getattr(choice, "message", None)),
                "finish_reason": getattr(choice, "finish_reason", None),
            }
            for choice in choices
        ]
    except Exception as error:
        return {"serialization_error": type(error).__name__}


def _langchain_input_payload(messages, serialized=None, callback_kwargs=None):
    """Serialize actual ChatModel messages and allowlisted invocation options."""
    try:
        from langchain_core.messages import message_to_dict

        batches = [
            [_json_ready_trace_value(message_to_dict(message)) for message in prompt]
            for prompt in messages
        ]
        message_payload = batches[0] if len(batches) == 1 else batches
        sources = []
        if isinstance(serialized, dict) and isinstance(serialized.get("kwargs"), dict):
            model_kwargs = serialized["kwargs"]
            sources.append(model_kwargs)
            if isinstance(model_kwargs.get("model_kwargs"), dict):
                sources.append(model_kwargs["model_kwargs"])
        if isinstance(callback_kwargs, dict):
            for name in ("invocation_params", "options"):
                value = callback_kwargs.get(name)
                if isinstance(value, dict):
                    sources.append(value)
        trace_options = {}
        for source in sources:
            for key in _LANGCHAIN_TRACE_OPTION_FIELDS:
                if key in source:
                    trace_options[key] = _json_ready_trace_value(source[key])
        return {"messages": message_payload, "options": trace_options}
    except Exception as error:
        return {"serialization_error": type(error).__name__}


def _langchain_output_payload(response):
    """Serialize returned ChatGeneration messages and tool calls, excluding hidden reasoning."""
    try:
        from langchain_core.messages import message_to_dict

        groups = []
        for group in getattr(response, "generations", None) or []:
            serialized_group = []
            for generation in group:
                message = getattr(generation, "message", None)
                if message is not None:
                    serialized_group.append(
                        _without_hidden_reasoning(
                            _json_ready_trace_value(message_to_dict(message)),
                        ),
                    )
                else:
                    serialized_group.append({"text": getattr(generation, "text", None)})
            groups.append(serialized_group)
        return groups[0] if len(groups) == 1 else groups
    except Exception as error:
        return {"serialization_error": type(error).__name__}


def _record_root_trace_metadata(observation, *, phase: str) -> bool:
    if not observation.trace_id:
        return False
    from backend.services.langfuse_service import environment_name, runtime_git_provenance

    commit, dirty = runtime_git_provenance()
    return observation.trace_metadata(
        run_id=uuid4().hex,
        experiment_id="llm-generation",
        condition_id="openrouter",
        phase=phase,
        started_at_utc=datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        environment=environment_name(),
        git_commit=commit,
        git_dirty=dirty,
        provenance_complete=bool(commit and dirty is False),
        is_official_evaluation=False,
    )


def _langchain_usage(response) -> dict:
    """Read provider-reported usage from LangChain results without estimating."""
    from collections.abc import Mapping

    candidates = []
    llm_output = getattr(response, "llm_output", None)
    if isinstance(llm_output, Mapping):
        candidates.extend((llm_output.get("token_usage"), llm_output.get("usage")))
    generations = getattr(response, "generations", None) or []
    for group in generations:
        for generation in group:
            message = getattr(generation, "message", None)
            if message is None:
                continue
            candidates.append(getattr(message, "usage_metadata", None))
            metadata = getattr(message, "response_metadata", None)
            if isinstance(metadata, Mapping):
                candidates.extend((metadata.get("token_usage"), metadata.get("usage")))

    usage = {}
    for candidate in candidates:
        if isinstance(candidate, Mapping):
            usage.update(candidate)
    model = None
    if isinstance(llm_output, Mapping):
        model = llm_output.get("model_name") or llm_output.get("model")
    if not model:
        for group in generations:
            for generation in group:
                metadata = getattr(getattr(generation, "message", None), "response_metadata", None)
                if isinstance(metadata, Mapping):
                    model = metadata.get("model_name") or metadata.get("model")
                    if model:
                        break
            if model:
                break
    finish_reason = None
    for group in generations:
        for generation in group:
            metadata = getattr(getattr(generation, "message", None), "response_metadata", None)
            if isinstance(metadata, Mapping):
                finish_reason = metadata.get("finish_reason") or metadata.get("stop_reason")
                if finish_reason:
                    break
        if finish_reason:
            break
    return {
        "model": model if isinstance(model, str) else None,
        "prompt_tokens": usage.get("prompt_tokens") if usage.get("prompt_tokens") is not None
                         else usage.get("input_tokens"),
        "completion_tokens": usage.get("completion_tokens") if usage.get("completion_tokens") is not None
                             else usage.get("output_tokens"),
        "total_tokens": usage.get("total_tokens"),
        "cost_usd": usage.get("cost_usd", usage.get("cost")),
        "finish_reason": finish_reason if isinstance(finish_reason, str) else None,
    }


_HEDGE_POOL = None
_HEDGE_LOCK = RLock()


def _hedge_pool():
    global _HEDGE_POOL
    with _HEDGE_LOCK:
        if _HEDGE_POOL is None:
            from concurrent.futures import ThreadPoolExecutor
            _HEDGE_POOL = ThreadPoolExecutor(max_workers=16, thread_name_prefix="llm-hedge")
        return _HEDGE_POOL


def _close_quietly(future) -> None:
    try:
        future.result().close()
    except Exception:  # noqa: BLE001 - 버린 쪽 응답은 결과와 무관하다
        pass


class _HedgeTransport:
    """채팅 요청이 hedge_s 안에 끝나지 않으면 같은 요청을 하나 더 보내 먼저 성공한 응답을 쓴다.

    같은 요청을 다시 보내므로 답의 내용 규칙은 바뀌지 않는다. 버린 요청의 비용은 LLMRunUsage에 잡히지 않는다.
    """

    def __init__(self, hedge_s: float, inner=None):
        import httpx

        self.hedge_s = hedge_s
        self.inner = inner if inner is not None else httpx.HTTPTransport()

    def handle_request(self, request):
        import httpx
        from concurrent.futures import FIRST_COMPLETED, wait

        if request.method != "POST" or not request.url.path.endswith("/chat/completions"):
            return self.inner.handle_request(request)
        body = request.read()

        def send():
            copy = httpx.Request(request.method, request.url, headers=request.headers,
                                 content=body, extensions=request.extensions)
            response = self.inner.handle_request(copy)
            response.read()
            return response

        pool = _hedge_pool()
        futures = [pool.submit(send)]
        done, _ = wait(futures, timeout=self.hedge_s)
        if not done:
            futures.append(pool.submit(send))
        last_bad, error = None, None
        while futures:
            done, _ = wait(futures, return_when=FIRST_COMPLETED)
            for future in done:
                futures.remove(future)
                try:
                    response = future.result()
                except Exception as exc:  # noqa: BLE001 - 남은 요청이 있으면 그 결과를 기다린다
                    error = error or exc
                    continue
                if response.status_code < 500 and response.status_code != 429:
                    for other in futures:
                        other.add_done_callback(_close_quietly)
                    return response
                if last_bad is not None:
                    last_bad.close()
                last_bad = response
        if last_bad is not None:
            return last_bad
        raise error

    def close(self) -> None:
        self.inner.close()


@lru_cache(maxsize=4)
def _hedged_http_client(hedge_s: float):
    import httpx

    return httpx.Client(transport=_HedgeTransport(hedge_s))


def _llm_hedge_seconds() -> float:
    raw = os.getenv("LLM_HEDGE_S", "").strip()
    if not raw:
        return 0.0
    try:
        value = float(raw)
    except ValueError:
        raise RuntimeError("LLM_HEDGE_S_INVALID") from None
    if not isfinite(value) or value < 0:
        raise RuntimeError("LLM_HEDGE_S_INVALID")
    return value


_PROFILE_KEYS = {"provider", "reasoning", "role_reasoning", "max_tokens_multiplier", "structured_output"}
_PROFILE_PROVIDER_KEYS = {"order", "only", "allow_fallbacks", "require_parameters"}
_REASONING_EFFORTS = {"low", "medium", "high"}
_STRUCTURED_METHODS = {"function_calling", "json_schema"}


def _invalid_profiles():
    return RuntimeError("OPENROUTER_MODEL_PROFILES_INVALID")


def _valid_reasoning(value) -> dict:
    if not isinstance(value, dict) or set(value) != {"effort"} or value["effort"] not in _REASONING_EFFORTS:
        raise _invalid_profiles()
    return {"effort": value["effort"]}


@lru_cache(maxsize=8)
def _parsed_model_profiles(raw: str) -> dict[str, dict]:
    """모델별 호출 설정(docs/specs/model-mix-oss.md). 허용하지 않는 키·값은 조용히 넘기지 않고 실패한다."""
    try:
        data = json.loads(raw)
    except ValueError:
        raise _invalid_profiles() from None
    if not isinstance(data, dict):
        raise _invalid_profiles()
    profiles = {}
    for model_id, profile in data.items():
        if not isinstance(model_id, str) or not model_id.strip() or not isinstance(profile, dict):
            raise _invalid_profiles()
        if not set(profile) <= _PROFILE_KEYS:
            raise _invalid_profiles()
        clean = {}
        provider = profile.get("provider", {})
        if not isinstance(provider, dict) or not set(provider) <= _PROFILE_PROVIDER_KEYS:
            raise _invalid_profiles()
        for key in ("order", "only"):
            if key in provider and (not isinstance(provider[key], list) or not provider[key]
                                    or not all(isinstance(x, str) and x.strip() for x in provider[key])):
                raise _invalid_profiles()
        for key in ("allow_fallbacks", "require_parameters"):
            if key in provider and type(provider[key]) is not bool:
                raise _invalid_profiles()
        clean["provider"] = dict(provider)
        if "reasoning" in profile:
            clean["reasoning"] = _valid_reasoning(profile["reasoning"])
        role_reasoning = profile.get("role_reasoning", {})
        if not isinstance(role_reasoning, dict):
            raise _invalid_profiles()
        clean["role_reasoning"] = {}
        for role_name, value in role_reasoning.items():
            if not isinstance(role_name, str) or not role_name:
                raise _invalid_profiles()
            clean["role_reasoning"][role_name] = _valid_reasoning(value)
        multiplier = profile.get("max_tokens_multiplier", 1)
        if type(multiplier) not in (int, float) or not isfinite(multiplier) or not 1 <= multiplier <= 4:
            raise _invalid_profiles()
        clean["max_tokens_multiplier"] = multiplier
        method = profile.get("structured_output", "function_calling")
        if method not in _STRUCTURED_METHODS:
            raise _invalid_profiles()
        clean["structured_output"] = method
        profiles[model_id.strip()] = clean
    return profiles


def model_profile(model_id: str | None) -> dict:
    raw = os.getenv("OPENROUTER_MODEL_PROFILES", "").strip()
    if not raw or not model_id:
        return {}
    return _parsed_model_profiles(raw).get(model_id, {})


def structured_output_method(model_id: str | None) -> str:
    """구조화 출력 방식. 설정이 없으면 지금과 같은 function_calling."""
    if generation_provider() == "modal":
        return "json_schema"
    return model_profile(model_id).get("structured_output", "function_calling")


def create_chat_model(
    *,
    max_tokens: int = 1024,
    temperature: float = 0.0,
    timeout: float = 30.0,
    role: str | None = None,
):
    """Create the LangChain ChatModel used by both the writer and Deep Agents.

    The returned ChatOpenAI supports ``bind_tools`` and ``with_structured_output``.
    SDK retries are disabled so LLMRunUsage can count each provider request.
    """
    if DEMO_MODE:
        raise RuntimeError("DEMO_MODE_REPLAY_NOT_IMPLEMENTED")
    provider = generation_provider()
    if provider != "openrouter":
        missing = generation_config_error()
        if missing:
            raise RuntimeError(f"{missing}_REQUIRED")
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(
            model=os.environ["MODAL_CHAT_MODEL"].strip(),
            api_key=os.environ["MODAL_LLM_API_KEY"].strip(),
            base_url=os.environ["MODAL_LLM_BASE_URL"].strip(),
            max_tokens=max_tokens,
            temperature=temperature,
            timeout=timeout,
            max_retries=0,
            extra_body=_modal_chat_body(),
        )
    role_env = {
        "evidence": "OPENROUTER_EVIDENCE_MODEL",
        "g4_standard_evidence": "OPENROUTER_STANDARD_MODEL",
        "g4_remediation_recheck": "OPENROUTER_DEEP_AGENT_MODEL",
        "deep_agent": "OPENROUTER_DEEP_AGENT_MODEL",
    }.get(role)
    model_id = (os.getenv(role_env, "").strip() if role_env else "") or os.getenv("OPENROUTER_CHAT_MODEL", "").strip()
    if not model_id:
        raise RuntimeError("OPENROUTER_CHAT_MODEL_REQUIRED")
    key = os.getenv("OPENROUTER_API_KEY")
    if not key:
        raise RuntimeError("OPENROUTER_API_KEY_REQUIRED")
    from langchain_openai import ChatOpenAI

    hedge_s = _llm_hedge_seconds()
    options = {"http_client": _hedged_http_client(hedge_s)} if hedge_s > 0 else {}
    profile = model_profile(model_id)
    # ZDR은 모델 설정과 관계없이 항상 강제한다.
    provider = {"allow_fallbacks": False, **profile.get("provider", {}), "zdr": True}
    extra_body = {"usage": {"include": True}, "provider": provider}
    reasoning = profile.get("role_reasoning", {}).get(role) or profile.get("reasoning")
    if reasoning:
        extra_body["reasoning"] = dict(reasoning)
    return ChatOpenAI(
        model=model_id,
        api_key=key,
        base_url=OPENROUTER_BASE_URL,
        max_tokens=int(max_tokens * profile.get("max_tokens_multiplier", 1)),
        temperature=temperature,
        timeout=timeout,
        max_retries=0,
        extra_body=extra_body,
        **options,
    )


def record_usage_to_observation(usage: LLMRunUsage, observation=None) -> bool:
    """Attach provider-reported totals to an existing Langfuse observation."""
    if observation is None:
        from backend.services.langfuse_service import current_observation
        observation = current_observation()
    summary = usage.snapshot()
    return observation.usage(
        input_tokens=summary["prompt_tokens"],
        output_tokens=summary["completion_tokens"],
        total_tokens=summary["total_tokens"],
        cost_usd=summary["cost_usd"],
    )


@lru_cache(maxsize=1)
def _client(timeout: float):
    from openai import OpenAI

    key = os.getenv("OPENROUTER_API_KEY")
    if not key:
        raise RuntimeError("OPENROUTER_API_KEY_REQUIRED")
    return OpenAI(api_key=key, base_url=OPENROUTER_BASE_URL, timeout=timeout, max_retries=0)


@lru_cache(maxsize=1)
def _modal_client(timeout: float):
    from openai import OpenAI

    missing = generation_config_error()
    if missing:
        raise RuntimeError(f"{missing}_REQUIRED")
    return OpenAI(
        api_key=os.environ["MODAL_LLM_API_KEY"].strip(),
        base_url=os.environ["MODAL_LLM_BASE_URL"].strip(),
        timeout=timeout,
        max_retries=0,
    )


def complete(messages: list[dict], *, model: str, max_tokens: int = 256, temperature: float | None = 0.0,
             timeout: float = 30.0, run_usage: LLMRunUsage | None = None,
             phase: str = "generation_smoke", max_retries: int = MAX_RETRIES,
             require_zdr: bool = False, comparison_metadata: dict | None = None) -> dict:
    """Call the configured generation provider with bounded retries."""
    if DEMO_MODE:
        raise RuntimeError("DEMO_MODE_REPLAY_NOT_IMPLEMENTED")
    if type(max_retries) is not int or not 0 <= max_retries <= MAX_RETRIES:
        raise ValueError("RETRY_LIMIT_INVALID")
    provider = generation_provider()
    if provider not in ("modal", "openrouter"):
        raise RuntimeError("SECU_LLM_PROVIDER_REQUIRED")
    from backend.services.langfuse_service import (
        flush_observations,
        has_active_observation,
        observe,
    )

    outer = not has_active_observation()
    attempt_index = 0
    failure_stage = "client_initialization"
    try:
        with observe("proj3.llm.complete", kind="span", model=model) as operation:
            if outer:
                _record_root_trace_metadata(operation, phase=phase)
            if comparison_metadata is not None and not operation.comparison_metadata(comparison_metadata):
                raise ValueError("COMPARISON_METADATA_INVALID")
            operation.generation_metadata(
                provider=provider, requested_model=model,
                temperature=temperature, max_tokens=max_tokens,
                result_status="started",
            )
            try:
                import openai

                client = _modal_client(timeout) if provider == "modal" else _client(timeout)
                retriable = (
                    openai.APIConnectionError, openai.APITimeoutError,
                    openai.RateLimitError, openai.InternalServerError,
                )
                call_started_at = time.perf_counter()
                extra_body = _modal_chat_body() if provider == "modal" else {"usage": {"include": True}}
                options = {"model": model, "messages": messages, "max_tokens": max_tokens,
                           "extra_body": extra_body}
                if temperature is not None:
                    options["temperature"] = temperature
                if require_zdr and provider == "openrouter":
                    options["extra_body"]["provider"] = {"zdr": True, "allow_fallbacks": False}
                for attempt in range(max_retries + 1):
                    next_index = attempt + 1
                    failure_stage = "request_budget"
                    request_id = run_usage.begin(model=model) if run_usage is not None else None
                    attempt_index = next_index
                    failure_stage = "provider_request"
                    retry_delay = None
                    with observe(
                        "proj3.llm.complete.attempt", kind="generation", model=model,
                    ) as generation:
                        if generation.id:
                            generation.generation_io(
                                input_payload=_json_ready_trace_value(options),
                            )
                        generation.generation_metadata(
                            provider=provider, requested_model=model,
                            temperature=temperature, max_tokens=max_tokens,
                            attempt_index=attempt_index, retry_count=attempt,
                            result_status="started",
                        )
                        try:
                            resp = client.chat.completions.create(**options)
                        except retriable as error:
                            if run_usage is not None:
                                run_usage.finish(request_id, success=False, error=error)
                            generation.generation_metadata(
                                provider=provider, requested_model=model,
                                temperature=temperature, max_tokens=max_tokens,
                                attempt_index=attempt_index, retry_count=attempt,
                                result_status="error", failure_stage="provider_request",
                                error_type=type(error).__name__,
                                provider_http_status=_provider_http_status(error),
                                usage_status="missing",
                            )
                            if attempt == max_retries:
                                raise
                            retry_delay = 2 ** attempt
                        except Exception as error:
                            if run_usage is not None:
                                run_usage.finish(request_id, success=False, error=error)
                            generation.generation_metadata(
                                provider=provider, requested_model=model,
                                temperature=temperature, max_tokens=max_tokens,
                                attempt_index=attempt_index, retry_count=attempt,
                                result_status="error", failure_stage="provider_request",
                                error_type=type(error).__name__,
                                provider_http_status=_provider_http_status(error),
                                usage_status="missing",
                            )
                            raise
                        else:
                            if generation.id:
                                generation.generation_io(
                                    output_payload=_openai_chat_output(resp),
                                )
                            failure_stage = "response_processing"
                            try:
                                provider_usage = getattr(resp, "usage", None)
                                choice = resp.choices[0]
                                response_text = choice.message.content or ""
                                returned_model = getattr(resp, "model", None)
                                reported_prompt_tokens = getattr(provider_usage, "prompt_tokens", None)
                                reported_completion_tokens = getattr(provider_usage, "completion_tokens", None)
                                total_tokens = _nonnegative_int(
                                    getattr(provider_usage, "total_tokens", None),
                                )
                                reported_cost_usd = (
                                    (getattr(provider_usage, "model_extra", None) or {}).get("cost")
                                    if provider_usage else None
                                )
                                prompt_tokens = _nonnegative_int(reported_prompt_tokens)
                                completion_tokens = _nonnegative_int(reported_completion_tokens)
                                cost_usd = _nonnegative_cost(reported_cost_usd)
                                finish_reason = getattr(choice, "finish_reason", None)
                            except Exception as error:
                                if run_usage is not None:
                                    run_usage.finish(request_id, success=False, error=error)
                                generation.generation_metadata(
                                    provider=provider, requested_model=model,
                                    attempt_index=attempt_index, retry_count=attempt,
                                    result_status="error", failure_stage="response_processing",
                                    error_type=type(error).__name__, usage_status="missing",
                                )
                                raise
                            if run_usage is not None:
                                run_usage.finish(
                                    request_id, success=True,
                                    model=returned_model if isinstance(returned_model, str) else None,
                                    prompt_tokens=reported_prompt_tokens,
                                    completion_tokens=reported_completion_tokens,
                                    total_tokens=total_tokens,
                                    cost_usd=reported_cost_usd,
                                )
                            generation.usage(
                                input_tokens=prompt_tokens,
                                output_tokens=completion_tokens,
                                total_tokens=total_tokens,
                                cost_usd=cost_usd,
                            )
                            generation.generation_metadata(
                                provider=provider, requested_model=model,
                                returned_model=returned_model if isinstance(returned_model, str) else None,
                                temperature=temperature, max_tokens=max_tokens,
                                attempt_index=attempt_index, retry_count=attempt,
                                result_status="success",
                                usage_status=_usage_status(
                                    prompt_tokens, completion_tokens, total_tokens, cost_usd,
                                ),
                                finish_reason=finish_reason if isinstance(finish_reason, str) else None,
                            )
                            break

                    if retry_delay is not None:
                        failure_stage = "retry_backoff"
                        with observe("proj3.llm.retry_backoff", kind="span") as backoff:
                            backoff.generation_metadata(
                                provider=provider, requested_model=model,
                                attempt_index=attempt_index, retry_count=attempt_index,
                                retry_delay_s=retry_delay, result_status="started",
                            )
                            try:
                                time.sleep(retry_delay)
                            except Exception as error:
                                backoff.generation_metadata(
                                    provider=provider, requested_model=model,
                                    attempt_index=attempt_index, retry_count=attempt_index,
                                    retry_delay_s=retry_delay, result_status="error",
                                    failure_stage="retry_backoff",
                                    error_type=type(error).__name__,
                                )
                                raise
                            backoff.generation_metadata(
                                provider=provider, requested_model=model,
                                attempt_index=attempt_index, retry_count=attempt_index,
                                retry_delay_s=retry_delay, result_status="success",
                            )
                        continue
                    break

                failure_stage = "response_processing"
                operation.generation_metadata(
                    provider=provider, requested_model=model,
                    returned_model=returned_model if isinstance(returned_model, str) else None,
                    temperature=temperature, max_tokens=max_tokens,
                    attempt_index=attempt_index, retry_count=max(0, attempt_index - 1),
                    result_status="success",
                    usage_status=_usage_status(
                        prompt_tokens, completion_tokens, total_tokens, cost_usd,
                    ),
                )
                return {
                    "text": response_text,
                    "model": returned_model,
                    "prompt_tokens": reported_prompt_tokens,
                    "completion_tokens": reported_completion_tokens,
                    "cost_usd": reported_cost_usd,
                    "latency_s": time.perf_counter() - call_started_at,
                    "attempts": attempt_index,
                    "total_tokens": total_tokens,
                    "response_id": getattr(resp, "id", None),
                    "provider": (getattr(resp, "model_extra", None) or {}).get("provider"),
                    "finish_reason": finish_reason,
                }
            except Exception as error:
                operation.generation_metadata(
                    provider=provider, requested_model=model,
                    attempt_index=attempt_index if attempt_index else None,
                    retry_count=max(0, attempt_index - 1),
                    result_status="error", failure_stage=failure_stage,
                    error_type=type(error).__name__,
                    provider_http_status=_provider_http_status(error),
                )
                raise
    finally:
        if outer:
            flush_observations()


def _rerank_api_key() -> str | None:
    """재정렬 전용 OpenRouter 키. 채팅 키는 ZDR 계정이라 Cohere 재정렬이 막혀 별도 키를 쓴다.

    OPENROUTER_API_KEY2가 비어 있으면 기존처럼 OPENROUTER_API_KEY를 쓴다.
    """
    return os.getenv("OPENROUTER_API_KEY2", "").strip() or os.getenv("OPENROUTER_API_KEY")


def rerank(query: str, documents: list[str], *, model: str, timeout: float = 60.0) -> dict:
    """OpenRouter rerank 요청 1회로 문서 점수(입력 순서)·비용(보고값, 없으면 None)·시도 횟수를 돌려준다."""
    if DEMO_MODE:
        raise RuntimeError("DEMO_MODE_REPLAY_NOT_IMPLEMENTED")
    import httpx

    key = _rerank_api_key()
    if not key:
        raise RuntimeError("OPENROUTER_API_KEY_REQUIRED")
    for attempt in range(MAX_RETRIES + 1):
        try:
            resp = httpx.post(
                f"{OPENROUTER_BASE_URL}/rerank",
                json={"model": model, "query": query, "documents": documents},
                headers={"Authorization": f"Bearer {key}"}, timeout=timeout,
            )
            if resp.status_code == 429 or resp.status_code >= 500:
                resp.raise_for_status()
            break
        except (httpx.TransportError, httpx.HTTPStatusError):
            if attempt == MAX_RETRIES:
                raise
            time.sleep(2 ** attempt)
    resp.raise_for_status()  # 4xx는 다시 시도하지 않는다.
    out = resp.json()
    scores: list[float | None] = [None] * len(documents)
    for item in out.get("results") or []:
        index = item.get("index")
        if type(index) is int and 0 <= index < len(documents):
            scores[index] = float(item["relevance_score"])
    if None in scores:
        raise RuntimeError("RERANK_COUNT_MISMATCH")
    return {
        "scores": scores,
        "model": out.get("model"),
        "cost_usd": _nonnegative_cost((out.get("usage") or {}).get("cost")),
        "attempts": attempt + 1,
    }


VOYAGE_BASE_URL = "https://api.voyageai.com/v1"


def _embed_voyage(texts: list[str], *, model: str, key: str, timeout: float) -> dict:
    """Voyage 공식 API로 임베딩한다. OpenRouter와 같은 모델이며 비용은 응답에 없어 None이다."""
    import httpx

    for attempt in range(MAX_RETRIES + 1):
        try:
            resp = httpx.post(
                f"{VOYAGE_BASE_URL}/embeddings",
                json={"model": model.removeprefix("voyageai/"), "input": texts},
                headers={"Authorization": f"Bearer {key}"}, timeout=timeout,
            )
            if resp.status_code == 429 or resp.status_code >= 500:
                resp.raise_for_status()
            break
        except (httpx.TransportError, httpx.HTTPStatusError):
            if attempt == MAX_RETRIES:
                raise
            time.sleep(2 ** attempt)
    resp.raise_for_status()  # 4xx는 다시 시도하지 않는다.
    out = resp.json()
    data = out.get("data") or []
    if len(data) != len(texts):
        raise RuntimeError("EMBEDDING_COUNT_MISMATCH")
    return {
        "vectors": [item["embedding"] for item in sorted(data, key=lambda item: item["index"])],
        "model": model,
        "prompt_tokens": (out.get("usage") or {}).get("total_tokens"),
        "cost_usd": None,
        "attempts": attempt + 1,
    }


def embed(texts: list[str], *, model: str, timeout: float = 60.0) -> dict:
    """문장 목록을 한 번에 임베딩해 vectors(입력 순서)·토큰·비용(보고값, 없으면 None)·시도 횟수를 돌려준다.

    VOYAGE_API_KEY가 있으면 voyageai/* 모델은 Voyage 공식 API로 보낸다(OpenRouter 키의 ZDR 계정은 voyage를 막는다).
    """
    if DEMO_MODE:
        raise RuntimeError("DEMO_MODE_REPLAY_NOT_IMPLEMENTED")
    voyage_key = os.getenv("VOYAGE_API_KEY", "").strip()
    if voyage_key and model.startswith("voyageai/"):
        return _embed_voyage(texts, model=model, key=voyage_key, timeout=timeout)
    import openai

    client = _client(timeout)
    retriable = (openai.APIConnectionError, openai.APITimeoutError, openai.RateLimitError, openai.InternalServerError)
    for attempt in range(MAX_RETRIES + 1):
        try:
            resp = client.embeddings.create(model=model, input=texts, encoding_format="float")
            break
        except retriable:
            if attempt == MAX_RETRIES:
                raise
            time.sleep(2 ** attempt)
    if len(resp.data) != len(texts):
        raise RuntimeError("EMBEDDING_COUNT_MISMATCH")
    usage = resp.usage
    return {
        "vectors": [d.embedding for d in sorted(resp.data, key=lambda d: d.index)],
        "model": resp.model,
        "prompt_tokens": usage.prompt_tokens if usage else None,
        "cost_usd": (usage.model_extra or {}).get("cost") if usage else None,
        "attempts": attempt + 1,
    }
