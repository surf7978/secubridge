"""EVIDENCE_REVIEW_INVALID 원인 진단: 측정 결과에 기록된 같은 후보로 근거 판정을 다시 호출해
EvidenceReview의 어떤 검사(answerable_ids invariant 또는 schema)에서 떨어지는지 기록한다.

사용: python evals/diag_evidence_review_invalid.py <결과.jsonl> <반복 수> <출력.jsonl>
대상: 결과 파일에서 failure_reason == EVIDENCE_REVIEW_INVALID 인 문항. 질문은 동결 v2 입력, 후보는
retrieval_steps[0].retrieved_chunk_ids(검색 1회차). 파일·코퍼스는 바꾸지 않는다.
"""
import collections, copy, json, os, sys
from pathlib import Path
ROOT = Path(os.environ.get("PROJ3_ROOT") or Path(__file__).resolve().parents[1]); sys.path.insert(0, str(ROOT))
from dotenv import load_dotenv
load_dotenv(os.environ.get("ENV_FILE") or ROOT / ".env", override=False)
os.environ.setdefault("OPENROUTER_CHAT_MODEL", "openai/gpt-4o-mini")
os.environ.update(DEMO_MODE="0", LANGFUSE_ENABLED="0")

from pydantic import ValidationError
from backend.rag.bm25 import load_chunks
from backend.rag import retrieve as R
from backend.graph.retrieval import normalize_hits
from backend.graph import llm_adapters as LA
from backend.graph.workflow_contracts import EvidenceReview
from backend.services.llm import LLMRunUsage

src, N, OUT = Path(sys.argv[1]), int(sys.argv[2]), Path(sys.argv[3])
data = {json.loads(l)["id"]: json.loads(l) for l in open(ROOT / "evals/dataset_v2.jsonl", encoding="utf-8")}
by_id = {r["chunk_id"]: r for r in load_chunks(R.CHUNKS)}
targets = [json.loads(l) for l in open(src, encoding="utf-8")]
targets = [r for r in targets if r.get("record_type") == "case_result" and r.get("failure_reason") == "EVIDENCE_REVIEW_INVALID"]

captured = {}
orig = LA._invoke_structured
def spy(schema, **kw):
    try:
        res = orig(schema, **kw)
    except ValidationError as exc:
        captured["schema_error"] = [e.get("type") + ":" + ".".join(map(str, e.get("loc", ()))) for e in exc.errors()][:5]
        raise
    captured["raw"] = res
    return res
LA._invoke_structured = spy
grader = LA.create_workflow_adapters()["evidence_grader"]

class RT:
    def __init__(self): self.context = {"workflow_run_usage": LLMRunUsage(max_attempts=4)}

summary = collections.Counter()
with OUT.open("w", encoding="utf-8") as f:
    for t in targets:
        cands = t["retrieval_steps"][0]["retrieved_chunk_ids"]
        raw = []
        for rank, cid in enumerate(cands, 1):
            r = copy.deepcopy(by_id[cid]); r.update(score=None, retrieval_method="bm25", rank=rank); raw.append(r)
        hits = normalize_hits(raw)
        q = data[t["id"]]["input"]
        for i in range(N):
            captured.clear()
            rec = {"id": t["id"], "task": t["task"], "i": i, "candidates": cands}
            try:
                out = grader(question=q, query=q, task=t["task"], retrieval_hits=hits, runtime=RT())
                rec.update(result="ok", sufficient=out.get("sufficient"))
            except Exception as e:
                rec.update(result=str(e), cause=str(e.__cause__) if e.__cause__ else None)
            if "schema_error" in captured:
                rec["schema_error"] = captured["schema_error"]
            res = captured.get("raw")
            if isinstance(res, EvidenceReview):
                rec["review"] = res.model_dump(mode="json")
                try:
                    res.answerable_ids(set(cands)); rec["invariant"] = None
                except ValueError as e:
                    rec["invariant"] = str(e)
            key = rec.get("invariant") or ("SCHEMA:" + ",".join(rec["schema_error"]) if "schema_error" in rec else rec["result"])
            summary[key] += 1
            f.write(json.dumps(rec, ensure_ascii=False) + "\n"); f.flush()
            print(t["id"], i, key, flush=True)
print(dict(summary))
