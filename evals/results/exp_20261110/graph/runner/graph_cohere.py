"""역할별 모델 비공식 측정. 저장소 코드는 바꾸지 않고 실행 중에만 역할별 모델을 덮어쓴다. 키 값은 출력하지 않는다.
사용: roletest.py preflight
     roletest.py labels <label> <role=model>
     roletest.py graph <label> <회수> [role=model ...] [--cases=1,2]
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json, os, runpy, subprocess, sys, time, urllib.request
from pathlib import Path
from threading import Lock
from dotenv import load_dotenv

HOME = Path(__file__).resolve().parent
MAIN = Path("/Users/kkwakbab/Sync/Kwak/3차 플젝 main")
load_dotenv(MAIN / ".env", override=False)
os.environ.update(
    DEMO_MODE="0", LANGFUSE_ENABLED="0", OPENROUTER_CHAT_MODEL="openai/gpt-4o-mini",
    DENSE_VECTOR_DIR=str(MAIN / "data" / "emb_api"), PYTHONDONTWRITEBYTECODE="1",
)
ROOT = Path("/Users/kkwakbab/Sync/Kwak/proj3-snap-8051691")
RESULTS = HOME / "results_graph"
RESULTS.mkdir(exist_ok=True)
KST = timezone(timedelta(hours=9))
action = sys.argv[1]

if action == "preflight":
    key = os.environ.get("OPENROUTER_API_KEY", "")
    print("OPENROUTER_API_KEY 있음:", bool(key), "| ANTHROPIC_API_KEY 있음:", bool(os.environ.get("ANTHROPIC_API_KEY")))
    if key:
        req = urllib.request.Request("https://openrouter.ai/api/v1/key", headers={"Authorization": f"Bearer {key}"})
        data = json.load(urllib.request.urlopen(req, timeout=20))["data"]
        print({k: data.get(k) for k in ("limit", "limit_remaining", "usage", "usage_daily", "is_free_tier")})
    sys.exit(0)

sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
args = sys.argv[2:]
cases = next((a.split("=", 1)[1] for a in args if a.startswith("--cases=")), None)
overrides = dict(a.split("=", 1) for a in args if "=" in a and not a.startswith("--"))
assert set(overrides) <= {"route", "evidence", "rewrite"}

import backend.graph.llm_adapters as adapters  # noqa: E402

_orig = adapters.create_chat_model
def _patched(*, role=None, **kw):
    if role == "evidence":
        kw["max_tokens"] = 800
    model = _orig(role=role, **kw)
    if role in overrides:
        model.model_name = overrides[role]
    return model
adapters.create_chat_model = _patched
if "--writer-completeness" in args:
    for _r in ("map_standard", "fix_plan", "recheck_items"):
        adapters._SYSTEM_PROMPTS[_r] += (" First identify the distinct items the question asks for. "
            "Write at least one claim for each item the candidate chunks state, and do not claim items they do not state.")
if "--verify-completeness" in args:
    adapters._SYSTEM_PROMPTS["verify"] += (" Also check completeness. Identify the distinct items the question asks for. "
        "If an item is stated in the candidate chunks but no draft claim covers it, set valid to false and name the missing item in the reason. "
        "Do not reject for items the candidate chunks do not state, and do not require implementation detail the question did not ask for.")
from typing import Annotated  # noqa: E402
from pydantic import Field  # noqa: E402
class _EvidenceDecision(adapters._Structured):
    relevant_ids: list[adapters._ChunkId] = Field(max_length=20)
    reason: Annotated[str, Field(max_length=1500)]
adapters._EvidenceDecision = _EvidenceDecision

# 검색기 덮어쓰기: 후보 20+20, cohere/rerank-4-pro. 저장소 코드는 바꾸지 않는다.
import time as _t, urllib.request as _u  # noqa: E402
from backend.rag import hybrid as _hy  # noqa: E402
from backend.rag.retrieve import load_index as _load  # noqa: E402
_hy.CANDIDATES_PER_RETRIEVER = 20
COHERE = "cohere/rerank-4-pro"
def _cohere(query, pool, score_pair):
    _, by_id = _load()
    ids = [c for c, _ in pool]
    body = json.dumps({"model": COHERE, "query": query, "documents": [_hy._CONTROL_CHARACTERS.sub(" ", by_id[c]["text"]) for c in ids]}).encode()
    for attempt in range(5):
        try:
            req = _u.Request("https://openrouter.ai/api/v1/rerank", data=body, headers={"Authorization": f"Bearer {os.environ['OPENROUTER_API_KEY']}", "Content-Type": "application/json"})
            with _u.urlopen(req, timeout=120) as res:
                out = json.loads(res.read().decode())
            scores = {ids[r["index"]]: r["relevance_score"] for r in out["results"]}
            if set(scores) != set(ids):
                raise ValueError("응답 문서 수 불일치")
            order = sorted(range(len(ids)), key=lambda i: (-scores[ids[i]], i))
            return [(ids[i], scores[ids[i]]) for i in order], (out.get("usage") or {}).get("cost")
        except Exception as e:
            print("cohere 재시도", attempt, type(e).__name__, flush=True)
            _t.sleep(3 * (attempt + 1))
    return None, None
_hy._rerank = _cohere

if action == "labels":
    label = args[0]
    sys.argv = ["run_route_labels.py", "--repeats", "3", "--output", str(RESULTS / f"labels_{label}.jsonl")]
    runpy.run_path(str(ROOT / "evals" / "run_route_labels.py"), run_name="__main__")
    sys.exit(0)

assert action == "graph"
label, runs = args[0], int(args[1])
CAP_PER_RUN = 0.30
from langgraph.checkpoint.memory import MemorySaver  # noqa: E402
from backend.graph.build import build_graph  # noqa: E402
from backend.graph.llm_adapters import MAX_WORKFLOW_LLM_ATTEMPTS, create_workflow_adapters  # noqa: E402
from backend.services.llm import LLMRunUsage  # noqa: E402
from evals.single_agent_baseline_contracts import EVALS, case_result, graph_input, validate_inputs  # noqa: E402

identity = validate_inputs(EVALS / "dataset_v2.jsonl", EVALS / "single_agent_baseline_tasks_v2.jsonl",
                           EVALS / "FROZEN.json", ROOT / "data" / "manifest.jsonl", require_v2=True)
assert identity["frozen"] is True
rows = identity["rows"]
if cases:
    wanted = {int(x) for x in cases.split(",")}
    rows = [r for r in rows if r["id"] in wanted]
commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
dirty = bool(subprocess.run(["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True).stdout.strip())
assert not dirty, "깨끗한 복제본에서만 실행"
graph = build_graph(checkpointer=MemorySaver(), approval_recorder=lambda *_: None, **create_workflow_adapters())
now = datetime.now(KST)
spent = {}
lock = Lock()

def one(n):
    spent[n] = 0.0
    out = RESULTS / f"{label}_{now:%Y%m%d_%H%M%S}_r{n}.jsonl"
    with out.open("x", encoding="utf-8") as f:
        f.write(json.dumps({"record_type": "run_metadata", "official": False, "preliminary": True, "label": label,
                            "measured_at_kst": now.isoformat(), "dataset_sha256": identity["dataset_sha256"],
                            "base_model": os.environ["OPENROUTER_CHAT_MODEL"], "role_overrides": overrides, "retriever": {"candidates_per_retriever": 20, "rerank": COHERE, "k": 5}, "verify_completeness": "--verify-completeness" in args, "writer_completeness": "--writer-completeness" in args,
                            "git_commit": commit, "git_dirty": False}, ensure_ascii=False) + "\n")
        for row in rows:
            cid = row["id"]; task = identity["task_map"][cid]["task"]
            if spent[n] >= CAP_PER_RUN:
                f.write(json.dumps(case_result(cid, task, None, {}, None, error_type="NOT_RUN_COST_CAP"), ensure_ascii=False) + "\n")
                continue
            usage = LLMRunUsage(max_attempts=MAX_WORKFLOW_LLM_ATTEMPTS); t = time.perf_counter(); gr = None; err = None; detail = None
            try:
                gr = graph.invoke(graph_input(row, task),
                                  config={"configurable": {"thread_id": f"{label}-{n}-{cid}"}, "recursion_limit": 25},
                                  context={"deep_agent_enabled": False, "multi_agent_enabled": False,
                                           "orchestration_mode": "single_agent", "workflow_run_usage": usage})
            except Exception as e:
                err = type(e).__name__; detail = str(e)[:400]
            snap = usage.snapshot()
            c = sum(r.get("cost_usd") or 0 for r in snap["requests"]) + ((gr or {}).get("rerank_cost_usd") or 0)
            spent[n] += c
            res = case_result(cid, task, gr, snap, None, error_type=err, graph_elapsed_s=time.perf_counter() - t)
            g = gr or {}
            res.update(x_error=detail, x_degraded=g.get("retrieval_degraded"), x_rerank_cost=g.get("rerank_cost_usd"), x_rerank_calls=g.get("rerank_calls"),
                       x_hit_ids=[h["chunk"]["chunk_id"] for h in g.get("retrieval_hits", [])],
                       x_graded_ids=[h["chunk"]["chunk_id"] for h in g.get("graded_hits", [])],
                       x_query=g.get("query"), x_evidence_reason=g.get("evidence_reason"))
            f.write(json.dumps(res, ensure_ascii=False) + "\n"); f.flush()
            print(n, cid, row["kind"][:3], res["final_status"], res.get("route_kind"), res.get("failure_reason"), err, res["x_degraded"], f"${spent[n]:.4f}", flush=True)

with ThreadPoolExecutor(runs) as ex:
    list(ex.map(one, range(1, runs + 1)))
print("완료", label, f"${sum(spent.values()):.4f}", flush=True)
