"""수정안 작성 진행 조회: 생성 요청과 같은 request_id로 체크포인트를 읽어 단계와 중간 결과 요약만 돌려준다.

그래프 실행 잠금을 잡지 않고 LLM을 부르지 않는다. 근거 본문·청크 ID·요구사항 문장·모델 이유는 내보내지 않는다.
"""
from collections import OrderedDict
from threading import Lock

from backend.contracts import Scope
from backend.graph.checkpointing import project_checkpoint_config

MAX_CANDIDATES = 5
_CACHE_LIMIT = 512
_execution_ids: "OrderedDict[tuple[str, str, str], str]" = OrderedDict()
_cache_lock = Lock()

# 다음에 실행될 노드 → 화면 단계. 표에 없는 노드는 앞 단계 표시를 유지하지 않고 working으로 둔다.
_STAGE_BY_NODE = {
    "supervisor": "retrieving",
    "retrieve": "retrieving",
    "rewrite_query": "retrieving",
    "grade_evidence": "grading",
    "g4_multi_agent": "multi_agent",
    "deep_agent": "multi_agent",
    "fix_plan_agent": "drafting",
    "standard_mapping_agent": "drafting",
    "recheck_agent": "drafting",
    "verify_draft": "verifying",
    "revise_draft": "verifying",
    "revise_answer": "verifying",
    "prune_rejected_claims": "verifying",
}
QUEUED = {"stage": "queued", "done": False, "candidates": [], "evidence": None}


def clear_cache() -> None:
    with _cache_lock:
        _execution_ids.clear()


def _execution_id(store, project_id: str, actor: str, request_id: str) -> str | None:
    key = (project_id, actor, request_id)
    with _cache_lock:
        if key in _execution_ids:
            return _execution_ids[key]
    with store.connection() as db:
        row = db.execute(
            "SELECT execution_id FROM wf_graph_operations "
            "WHERE project_id=? AND actor_id=? AND request_id=? AND action='generate'",
            (project_id, actor, request_id),
        ).fetchone()
    if not row:
        return None
    with _cache_lock:
        _execution_ids[key] = row["execution_id"]
        while len(_execution_ids) > _CACHE_LIMIT:
            _execution_ids.popitem(last=False)
    return row["execution_id"]


def _candidates(hits) -> list[dict]:
    result = []
    for hit in hits if isinstance(hits, list) else []:
        chunk = hit.get("chunk") if isinstance(hit, dict) else None
        if not isinstance(chunk, dict):
            continue
        result.append({
            "document_title": chunk.get("document_title") if isinstance(chunk.get("document_title"), str) else None,
            "page_start": chunk.get("page_start") if type(chunk.get("page_start")) is int else None,
            "page_end": chunk.get("page_end") if type(chunk.get("page_end")) is int else None,
        })
        if len(result) == MAX_CANDIDATES:
            break
    return result


def _evidence(review) -> dict | None:
    if not isinstance(review, dict) or type(review.get("sufficient")) is not bool:
        return None
    counts = {"supported": 0, "partial": 0, "unsupported": 0}
    for item in review.get("requirements") or []:
        support = item.get("support") if isinstance(item, dict) else None
        if support in counts:
            counts[support] += 1
    return {"sufficient": review["sufficient"], **counts}


def summarize(snapshot) -> dict:
    values = getattr(snapshot, "values", None) or {}
    if not values:
        return {**QUEUED, "stage": "starting"}
    pending = tuple(getattr(snapshot, "next", ()) or ())
    interrupted = any(getattr(task, "interrupts", ()) for task in getattr(snapshot, "tasks", ()) or ())
    done = not pending or interrupted
    if done:
        stage = "done"
    else:
        stage = next((_STAGE_BY_NODE[name] for name in pending if name in _STAGE_BY_NODE), "working")
    return {
        "stage": stage,
        "done": done,
        "candidates": _candidates(values.get("retrieval_hits")),
        "evidence": _evidence(values.get("evidence_review")),
    }


def progress(request, service, project_id: str, actor: str, request_id: str) -> dict:
    graph = getattr(request.app.state, "graph", None)
    # LangGraph를 쓰지 않는 저장소(로컬 SQLite)에는 작업 기록 표가 없다.
    if graph is None or not getattr(service, "require_langgraph", False):
        return dict(QUEUED)
    execution_id = _execution_id(service.store, project_id, actor, request_id)
    if execution_id is None:
        return dict(QUEUED)
    config = project_checkpoint_config(Scope(user_id=actor, project_id=project_id), execution_id)
    return summarize(graph.get_state(config))
