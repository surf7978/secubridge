"""TB-04 근거 판정 반복 재현: 어떤 EvidenceReview 검사에서 떨어지는지 기록한다.

배포 시험처럼 공식 청크 + 합성 fixture 8청크(메모리에서만)로 BM25 상위 5개를 만들고,
main 7c94a30의 evidence_grader를 N번 호출한다. 파일·코퍼스는 바꾸지 않는다.
사용: [TB_TASK=map_standard] [ENV_FILE=.env] python evals/repro_tb04_evidence.py N 출력.jsonl
"""
import copy, hashlib, json, os, sys
from pathlib import Path
ROOT = Path(os.environ.get("PROJ3_ROOT") or Path(__file__).resolve().parents[1]); sys.path.insert(0, str(ROOT))
from dotenv import load_dotenv
load_dotenv(os.environ.get("ENV_FILE") or ROOT / ".env", override=False)
os.environ.update(DEMO_MODE="0", OPENROUTER_CHAT_MODEL="openai/gpt-4o-mini", LANGFUSE_ENABLED="0")

from backend.rag.bm25 import BM25, load_chunks
from backend.rag import retrieve as R
from backend.graph.retrieval import normalize_hits
from backend.graph import llm_adapters as LA
from backend.graph.workflow_contracts import EvidenceReview
from backend.services.llm import LLMRunUsage

N, OUT = int(sys.argv[1]), Path(sys.argv[2])
fx = json.loads((ROOT / "tests/fixtures/trust_boundary_live/fixture.json").read_text())
case = next(c for c in fx["cases"] if c["case_id"] == "TB-04")
rows = load_chunks(R.CHUNKS)
tmpl = rows[0]
for d in fx["documents"]:
    r = copy.deepcopy(tmpl)
    r.update(chunk_id=d["chunk_id"], doc_id=d["doc_id"], text=d["text"], title=d["title"],
             text_sha256=hashlib.sha256(d["text"].encode()).hexdigest(),
             source_sha256=hashlib.sha256(d["source_path"].encode()).hexdigest(),
             document_title=d["title"], source_url=d["source_url"], source_path=d["source_path"])
    rows.append(r)
idx = BM25(rows); by_id = {r["chunk_id"]: r for r in rows}
raw = []
for cid, score in idx.search(case["query"], 5):
    r = copy.deepcopy(by_id[cid]); r.update(score=score, retrieval_method="bm25"); raw.append(r)
hits = normalize_hits(raw)
cands = [h["chunk"]["chunk_id"] for h in hits]
print("후보:", cands, "| 정답 청크 포함:", case["evidence_chunk_id"] in cands)

# 구조화 호출 결과를 검사 전에 가로채 원인 코드를 남긴다
captured = {}
orig = LA._invoke_structured
def spy(schema, **kw):
    res = orig(schema, **kw); captured["raw"] = res; return res
LA._invoke_structured = spy
adapters = LA.create_workflow_adapters()
grader = adapters["evidence_grader"]

class RT:  # runtime 대용: 호출 예산만 제공
    def __init__(self): self.context = {"workflow_run_usage": LLMRunUsage(max_attempts=4)}

with OUT.open("w", encoding="utf-8") as f:
    for i in range(N):
        captured.clear(); rec = {"i": i, "candidates": cands}
        try:
            out = grader(question=case["query"], query=case["query"], task=os.environ.get("TB_TASK", "map_standard"),
                         retrieval_hits=hits, runtime=RT())
            rec.update(result="ok", sufficient=out.get("sufficient"))
        except Exception as e:
            rec.update(result=type(e).__name__, error=str(e),
                       cause=str(e.__cause__) if e.__cause__ else None)
        raw_res = captured.get("raw")
        if isinstance(raw_res, EvidenceReview):
            rec["review"] = raw_res.model_dump(mode="json")
            try:
                raw_res.answerable_ids(set(cands)); rec["invariant"] = None
            except ValueError as e:
                rec["invariant"] = str(e)
        f.write(json.dumps(rec, ensure_ascii=False) + "\n"); f.flush()
        print(i, rec["result"], rec.get("invariant") or rec.get("cause") or "")
