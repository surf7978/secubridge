"""사람 판정용 검토 시트를 만든다: evals/v1_review_sheet.md.

관련 질문마다 BM25·KURE-v1·RRF 상위 후보를 합쳐 보여 준다. 판정자는 후보에 얽매이지 말고
원문에서 직접 찾아도 되고, 후보에 정답이 없으면 그것도 기록한다(후보가 검색기 결과라서
베이스라인이 유리해지는 편향을 줄이려는 장치). 비관련 질문은 probe 키워드 히트 수와 상위 후보를 보여 준다.

    python evals/make_review_sheet.py            # v1_draft.jsonl -> v1_review_sheet.md
"""
import json
import re
from pathlib import Path

from retrievers import BM25, Dense, load_chunks, rrf

EVALS = Path(__file__).resolve().parent
TOP = 8
# PDF 추출 청크에 NUL·BEL 같은 제어문자가 섞여 있다. 시트에 남기면 git이 파일을 바이너리로 판단한다.
CTRL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def main() -> None:
    chunks = load_chunks()
    by_id = {c["chunk_id"]: c for c in chunks}
    bm25, dense = BM25(chunks), Dense(chunks)
    rows = [json.loads(line) for line in (EVALS / "v1_draft.jsonl").open(encoding="utf-8")]
    out = ["# v1 판정 시트 (사람 판정용)", "",
           "관련 질문: 후보 중 질문에 답할 수 있는 청크 id를 `v1_draft.jsonl`의 `gold_chunks`에 적는다. 후보에 없으면 원문에서 직접 찾고, 못 찾으면 `why`에 적고 비관련으로 바꾼다.",
           "비관련 질문: 상위 후보 중 답이 있는 것이 하나라도 있으면 비관련이 아니다. `why`에 확인한 근거를 적는다.", ""]
    for r in rows:
        q = r["input"]
        b = [c for c, _ in bm25.search(q, TOP)]
        d = [c for c, _ in dense.search(q, TOP)]
        pool = list(dict.fromkeys(rrf([b, d], TOP) + b + d))
        out += [f"## #{r['id']} [{r['kind']}{'/' + r['irrelevant_type'] if r.get('irrelevant_type') else ''}] {q}", ""]
        if r["kind"] == "irrelevant":
            hit = sum(all(p.lower() in c["text"].lower() for p in r["probe"]) for c in chunks)
            out += [f"probe {r['probe']} 를 모두 담은 청크: **{hit}개**", ""]
            pool = pool[:5]
        else:
            out += [f"기대: {r['expected']}", ""]
        for cid in pool:
            c = by_id[cid]
            pg = f"p.{c['page_start']}" if c.get("page_start") else ""
            text = CTRL.sub(" ", c["text"]).replace("\n", " ")[:260]
            out.append(f"- [ ] `{cid}` {c['source_path']} {pg} | {c['section'] or ''}\n  > {text}")
        out.append("")
    (EVALS / "v1_review_sheet.md").write_text("\n".join(out), encoding="utf-8")
    print("저장:", EVALS / "v1_review_sheet.md")


if __name__ == "__main__":
    main()
