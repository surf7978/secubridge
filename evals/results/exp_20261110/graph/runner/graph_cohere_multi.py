"""단일·멀티 비공식 비교(graph_cohere.py + --multi). 역할별 모델 비공식 측정. 저장소 코드는 바꾸지 않고 실행 중에만 역할별 모델을 덮어쓴다. 키 값은 출력하지 않는다.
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
    # .env 값이 있어도 서브에이전트 모델을 표와 같게 고정한다.
    OPENROUTER_STANDARD_MODEL="openai/gpt-4o-mini", OPENROUTER_DEEP_AGENT_MODEL="openai/gpt-4o-mini",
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
assert set(overrides) <= {"route", "evidence", "rewrite", "verify"}

import backend.graph.llm_adapters as adapters  # noqa: E402

EVIDENCE_MAX_TOKENS = int(next((a.split("=", 1)[1] for a in args if a.startswith("--evidence-max-tokens=")), "800"))
_orig = adapters.create_chat_model
def _patched(*, role=None, **kw):
    if role == "evidence":
        kw["max_tokens"] = EVIDENCE_MAX_TOKENS  # 사전 등록: 문서채점_출력한도_사전등록_20261107.md (기본 800)
    model = _orig(role=role, **kw)
    if role in overrides:
        model.model_name = overrides[role]
    return model
adapters.create_chat_model = _patched
if "--memo-no-retest" in args:  # 사전 등록: 멀티_수정단계_개선_사전등록_20261106.md
    import copy
    _orig_invoke = adapters._invoke_structured
    def _invoke_no_retest(*a, prompt_name, payload, **kw):
        memo = payload.get("analysis_memo") if prompt_name == "fix_plan" else None
        if isinstance(memo, dict) and isinstance(memo.get("remediation_recheck"), dict):
            payload = {**payload, "analysis_memo": copy.deepcopy(memo)}
            payload["analysis_memo"]["remediation_recheck"].pop("retest_items", None)
        return _orig_invoke(*a, prompt_name=prompt_name, payload=payload, **kw)
    adapters._invoke_structured = _invoke_no_retest
if "--anthropic-haiku" in args:  # 모든 LLM 역할을 Anthropic 키로 Claude Haiku 5.5에 직접 보낸다(비공식 비교). 재정렬·임베딩은 그대로.
    from langchain_anthropic import ChatAnthropic
    import backend.services.llm as _llm
    import backend.graph.deep_agent as _da
    import backend.graph.deep_agent_eval_nodes as _dae
    HAIKU = "claude-haiku-5-5"
    assert os.environ.get("ANTHROPIC_API_KEY"), "ANTHROPIC_API_KEY 필요"
    class _HaikuChat(ChatAnthropic):
        # deep_agent.py가 공급자를 openai로만 허용하므로 측정에서만 같은 값으로 보고한다. 실제 호출은 Anthropic API다.
        def _get_ls_params(self, stop=None, **kwargs):
            params = super()._get_ls_params(stop=stop, **kwargs)
            params["ls_provider"] = "openai"
            return params
    def _haiku(*, max_tokens=1024, temperature=0.0, timeout=30.0, role=None):
        # Haiku 5.5는 기본값이 아닌 temperature를 거절하므로 보내지 않는다. 구조화 출력의 강제 도구 호출과 맞추려고 thinking은 끈다.
        # 같은 내용을 4o-mini보다 길게 써서 1000 토큰 한도에서 도구 입력이 잘렸다(스모크 #1). 출력 한도를 2배로 둔다.
        if role == "evidence":
            max_tokens = 800
        return _HaikuChat(model=HAIKU, max_tokens=max_tokens * 2, default_request_timeout=max(timeout, 60.0),
                          max_retries=0, thinking={"type": "disabled"})
    adapters.create_chat_model = _da.create_chat_model = _dae.create_chat_model = _haiku
    _orig_usage = _llm._langchain_usage
    def _usage_with_cost(response):  # Anthropic 응답에는 비용이 없어 토큰으로 계산한다($0.10/$0.50 per 1M, 10만 토큰 이하).
        v = _orig_usage(response)
        if v.get("cost_usd") is None and v.get("prompt_tokens") is not None and v.get("completion_tokens") is not None:
            v["cost_usd"] = v["prompt_tokens"] * 0.10 / 1e6 + v["completion_tokens"] * 0.50 / 1e6
        return v
    _llm._langchain_usage = _usage_with_cost
    import re as _re
    _vsr_base = _da.validate_structured_result
    def _vsr_unfence(result, schema):
        # Haiku는 deep agent 최종 JSON을 ```json 코드 블록으로 감싼다(스모크 #1·#3). 형식 차이만 벗기고 내용 검증은 원래 함수가 한다.
        msgs = result.get("messages") if isinstance(result, dict) else None
        last = msgs[-1] if msgs else None
        text = getattr(last, "content", None)
        if isinstance(text, str):
            m = _re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, _re.S)
            if m:
                result = {**result, "messages": [*msgs[:-1], last.model_copy(update={"content": m.group(1)})]}
        return _vsr_base(result, schema)
    _da.validate_structured_result = _vsr_unfence
    if "--debug-g4" in args:  # 진단용: deep agent 구조화 결과가 거절된 이유를 출력한다.
        _orig_vsr = _da.validate_structured_result
        def _dbg_vsr(result, schema):
            try:
                out = _orig_vsr(result, schema)
                print("G4 결과", type(out).__name__, getattr(out, "code_specific_analysis_available", None), flush=True)
                return out
            except Exception as exc:
                sr = result.get("structured_response") if isinstance(result, dict) else None
                last = (result.get("messages") or [None])[-1] if isinstance(result, dict) else None
                print("G4 거절", repr(exc)[:300], "| structured_response", repr(sr)[:300], "| 마지막 메시지", repr(getattr(last, "content", last))[:500], flush=True)
                raise
        _da.validate_structured_result = _dbg_vsr
if "--verify-haiku" in args:  # 검증기만 Anthropic 직접 호출 Claude Haiku 5.5로 바꾼다(비공식). 사전 등록: 검증기_모델_교체_사전등록_20261106.md
    from langchain_anthropic import ChatAnthropic
    import backend.services.llm as _llm
    assert os.environ.get("ANTHROPIC_API_KEY"), "ANTHROPIC_API_KEY 필요"
    _base_ccm = adapters.create_chat_model
    def _verify_haiku(*, role=None, max_tokens=1024, temperature=0.0, timeout=30.0):
        if role != "verify":
            return _base_ccm(role=role, max_tokens=max_tokens, temperature=temperature, timeout=timeout)
        # Haiku 5.5는 기본값이 아닌 temperature를 거절해 보내지 않는다. 출력 한도는 --anthropic-haiku와 같게 2배.
        return ChatAnthropic(model="claude-haiku-5-5", max_tokens=max_tokens * 2, default_request_timeout=max(timeout, 60.0),
                             max_retries=0, thinking={"type": "disabled"})
    adapters.create_chat_model = _verify_haiku
    _orig_usage2 = _llm._langchain_usage
    def _usage_with_cost2(response):  # Anthropic 응답에는 비용이 없어 토큰으로 계산한다($0.10/$0.50 per 1M).
        v = _orig_usage2(response)
        if v.get("cost_usd") is None and v.get("prompt_tokens") is not None and v.get("completion_tokens") is not None:
            v["cost_usd"] = v["prompt_tokens"] * 0.10 / 1e6 + v["completion_tokens"] * 0.50 / 1e6
        return v
    _llm._langchain_usage = _usage_with_cost2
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
RERANK_CONTEXT = "--rerank-context" in args  # 사전 등록: Cohere_문서명입력_그래프측정_사전등록_20261110.md
def _doc_text(by_id, c):
    body = _hy._CONTROL_CHARACTERS.sub(" ", by_id[c]["text"])
    if not RERANK_CONTEXT:
        return body
    import unicodedata
    from pathlib import PurePosixPath
    head = "문서: " + unicodedata.normalize("NFC", PurePosixPath(by_id[c]["source_path"]).stem)
    sec = by_id[c].get("section")
    if sec and str(sec).strip() not in ("", "None"):
        head += "\n섹션: " + str(sec)
    return head + "\n\n" + body
def _cohere(query, pool, score_pair):
    _, by_id = _load()
    ids = [c for c, _ in pool]
    body = json.dumps({"model": COHERE, "query": query, "documents": [_doc_text(by_id, c) for c in ids]}).encode()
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
CAP_PER_RUN = 0.50
MULTI = "--multi" in args
DEEP = next((x.split("=", 1)[1] for x in args if x.startswith("--deep-model=")), None)
if DEEP:  # ② 조치·재검사 에이전트 모델만 바꾼다 (사전 등록: 서브에이전트_모델_사전등록_20261106.md)
    os.environ["OPENROUTER_DEEP_AGENT_MODEL"] = DEEP
from langgraph.checkpoint.memory import MemorySaver  # noqa: E402
from backend.graph.build import build_graph  # noqa: E402
from backend.graph.llm_adapters import MAX_WORKFLOW_LLM_ATTEMPTS, create_workflow_adapters  # noqa: E402
from backend.services.llm import LLMRunUsage  # noqa: E402
from evals.single_agent_baseline_contracts import EVALS, case_result, graph_input, validate_inputs  # noqa: E402

GEN_DATASET = next((a.split("=", 1)[1] for a in args if a.startswith("--dataset=")), None)
if GEN_DATASET:  # 비공식 생성 평가셋(동결 아님). 사전 등록: 생성평가셋_측정_사전등록_20261110.md
    from evals.single_agent_baseline_contracts import _read_jsonl, _load_task_map  # noqa: E402
    from backend.services.artifact_identity import sha256_utf8_lf  # noqa: E402
    _gen_rows = _read_jsonl(Path(GEN_DATASET))
    _manifest_sha = sha256_utf8_lf(ROOT / "data" / "manifest.jsonl")
    assert {r["corpus_version"] for r in _gen_rows} == {_manifest_sha[:12]}, "corpus version mismatch"
    identity = {"rows": _gen_rows, "frozen": False, "dataset_sha256": sha256_utf8_lf(Path(GEN_DATASET)),
                "task_map": _load_task_map(Path(next(a.split("=", 1)[1] for a in args if a.startswith("--tasks="))),
                                           {r["id"] for r in _gen_rows})}
else:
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
_adapters = create_workflow_adapters()
if "--revise-with-draft" in args:  # 사전 등록: 수정단계_이전초안_사전등록_20261106.md
    for _r in ("map_standard", "fix_plan", "recheck_items"):
        adapters._SYSTEM_PROMPTS[_r] += (" When verification_feedback.valid is false, verification_feedback.previous_draft_claims holds your previous draft and "
            "verification_feedback.reason holds the verifier's objection. Keep previous claims the reason does not object to. Fix or remove each claim "
            "the reason objects to so that the text of the chunks it cites directly supports it. Do not add new unsupported claims.")
    def _with_draft(agent):
        def wrapped(state, *, runtime, analysis_memo=None, verification_feedback=None):
            fb = dict(verification_feedback or {})
            if fb and fb.get("valid") is False and (state.get("draft") or {}).get("claims"):
                fb["previous_draft_claims"] = state["draft"]["claims"]
            return agent(state, runtime=runtime, analysis_memo=analysis_memo, verification_feedback=fb)
        return wrapped
    for _k in ("standard_mapping_agent", "fix_plan_agent", "recheck_agent"):
        _adapters[_k] = _with_draft(_adapters[_k])
if "--writer-law-first" in args:  # 사전 등록: 작성기_법령우선인용_사전등록_20261110.md
    for _r in ("map_standard", "fix_plan", "recheck_items"):
        adapters._SYSTEM_PROMPTS[_r] += (" When the question asks whether a standard, obligation, criterion, or target scope exists or what it requires, "
            "and the candidate chunks include an original statute, public notice, guideline, or its annex (별표) that directly states it, "
            "cite that original source for the claim. Cite commentary guides or reposted copies in addition only when they add detail the original "
            "does not state. Do not cite an original source that does not directly support the claim.")
TOP_K = int(next((x.split("=", 1)[1] for x in args if x.startswith("--k=")), "5"))
if TOP_K != 5:  # 비공식: 최종 검색 개수만 바꾼다. 저장소 코드는 바꾸지 않는다.
    import backend.graph.retrieval as _gr, backend.graph.build as _gb
    _gr.RETRIEVAL_TOP_K = _gb.RETRIEVAL_TOP_K = TOP_K
WORKFLOW_ATTEMPTS = MAX_WORKFLOW_LLM_ATTEMPTS
if "--verify-sentid-item" in args:  # 사전 등록: 검증기_번호선택_질문항목_사전등록_20261106.md (4차 변형, 2단계)
    sys.path.insert(0, str(HOME))
    import verify_sentid_item as _vsi
    _vsi.ITEM_RULE = "--verify-item-rule" in args  # 사전 등록: 질문항목_주체시점_규칙_사전등록_20261107.md
    _vsi.ITEM_EVIDENCE = "--verify-item-evidence" in args  # 사전 등록: 질문항목_근거대조_재현비교_사전등록_20261107.md 2단계
    _vsi.install(adapters, _adapters)
    WORKFLOW_ATTEMPTS = MAX_WORKFLOW_LLM_ATTEMPTS + 2  # 검증 1회당 질문 항목 호출이 1회 늘어 최대 2회 추가
    if "--verify-prune" in args:  # 사전 등록: 주장단위_처리_사전등록_20261107.md
        import backend.graph.build as _gb2
        _vsi.install_prune(_gb2)
if "--writer-drop-unknown" in args or "--scope-alias" in args:
    sys.path.insert(0, str(HOME))
    import runtime_guards as _rg
    if "--writer-drop-unknown" in args:  # 사전 등록: 후보밖인용_처리_사전등록_20261110.md
        _rg.install_writer_drop_unknown(adapters)
        WORKFLOW_ATTEMPTS += 1  # 남은 주장이 없을 때 작성기 1회 재호출
    if "--scope-alias" in args:  # 사전 등록: 범위식별자_약어대응_사전등록_20261110.md
        import backend.graph.build as _gb3
        _rg.install_scope_alias(_gb3)
graph = build_graph(checkpointer=MemorySaver(), approval_recorder=lambda *_: None, **_adapters)
now = datetime.now(KST)
spent = {}
lock = Lock()

def one(n):
    spent[n] = 0.0
    out = RESULTS / f"{label}_{now:%Y%m%d_%H%M%S}_r{n}.jsonl"
    with out.open("x", encoding="utf-8") as f:
        f.write(json.dumps({"record_type": "run_metadata", "official": False, "preliminary": True, "label": label,
                            "measured_at_kst": now.isoformat(), "dataset_sha256": identity["dataset_sha256"],
                            "base_model": os.environ["OPENROUTER_CHAT_MODEL"], "role_overrides": overrides, "retriever": {"candidates_per_retriever": 20, "rerank": COHERE, "k": TOP_K}, "multi_agent_enabled": MULTI, "standard_model": os.environ["OPENROUTER_STANDARD_MODEL"], "deep_agent_model": os.environ["OPENROUTER_DEEP_AGENT_MODEL"], "verify_completeness": "--verify-completeness" in args, "writer_completeness": "--writer-completeness" in args,
                            "flags": [a for a in args if a.startswith("--")],
                            "git_commit": commit, "git_dirty": False}, ensure_ascii=False) + "\n")
        for row in rows:
            cid = row["id"]; task = identity["task_map"][cid]["task"]
            if spent[n] >= CAP_PER_RUN:
                f.write(json.dumps(case_result(cid, task, None, {}, None, error_type="NOT_RUN_COST_CAP"), ensure_ascii=False) + "\n")
                continue
            usage = LLMRunUsage(max_attempts=WORKFLOW_ATTEMPTS); t = time.perf_counter(); gr = None; err = None; detail = None
            try:
                gr = graph.invoke(graph_input(row, task),
                                  config={"configurable": {"thread_id": f"{label}-{n}-{cid}"}, "recursion_limit": 25},
                                  context={"deep_agent_enabled": False, "multi_agent_enabled": MULTI,
                                           "orchestration_mode": "g4_multi_agent" if MULTI else "single_agent", "workflow_run_usage": usage})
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
                       x_multi_error=g.get("multi_agent_error_type"), x_multi_memo=g.get("multi_agent_memo"), x_query=g.get("query"), x_evidence_reason=g.get("evidence_reason"))
            if "--trace" in args:  # 진단용: 검증 사유와 단계별 초안 주장을 체크포인트에서 꺼내 기록한다.
                tr, seen = [], set()
                for s in reversed(list(graph.get_state_history({"configurable": {"thread_id": f"{label}-{n}-{cid}"}}))):
                    v = s.values or {}
                    item = {"next": list(s.next), "retry": v.get("verification_retry_count"), "verification": v.get("verification_result"),
                            "claims": [(c.get("text"), c.get("citation_ids")) for c in ((v.get("draft") or {}).get("claims") or [])]}
                    key = json.dumps(item, ensure_ascii=False, sort_keys=True, default=str)
                    if key not in seen and (item["verification"] or item["claims"]):
                        seen.add(key); tr.append(item)
                res["x_trace"] = tr
            f.write(json.dumps(res, ensure_ascii=False, default=str) + "\n"); f.flush()
            print(n, cid, row["kind"][:3], res["final_status"], res.get("route_kind"), res.get("failure_reason"), err, res["x_degraded"], f"${spent[n]:.4f}", flush=True)

with ThreadPoolExecutor(runs) as ex:
    list(ex.map(one, range(1, runs + 1)))
if "--writer-drop-unknown" in args or "--scope-alias" in args:
    print("보정 통계", _rg.STATS, flush=True)
print("완료", label, f"${sum(spent.values()):.4f}", flush=True)
