"""동결 v2 관련 25문항의 정답 청크를 두 번째 판정자가 가린 채 다시 판정하는 시트를 만든다.

후보 = 동결 v2 정답 청크 전부 + 정답이 아닌 비교 청크(문항마다 BM25 상위 비정답 2개, 정답 청크의 앞뒤
청크 1개, 30% 확률로 다른 문서의 무작위 대조 청크 1개). 정답 청크와 문자 8-gram을 50% 이상 공유하는
청크와 v3 동등 청크(같은 내용의 다른 문서)는 "정본 1개" 규칙과 섞이지 않도록 비교 청크에서 뺀다.
시트에는 질문만 보여 주고 기대 답·정답 여부·후보 출처를 적지 않는다. 정답표는 따로 저장한다.
외부 호출 없음, 고정 시드.

    python -m evals.make_v2_gold_recheck_sheet --sheet <md> --key <json>
"""
import argparse
import json
import random
import re
from pathlib import Path

from backend.rag.bm25 import BM25, load_chunks
from backend.services.artifact_identity import sha256_utf8_lf

ROOT = Path(__file__).resolve().parents[1]
CHUNKS = ROOT / "data/chunks.jsonl"
V2 = ROOT / "evals/dataset_v2.jsonl"
V3 = ROOT / "evals/dataset_v3.jsonl"
SEED = 20261111
BM25_NEGATIVES, CONTROL_RATE, MAX_CHARS = 2, 0.3, 2000
CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
ID = re.compile(r"^(doc-\d+)-c(\d+)$")

# 원래 정답을 정한 사람(EVAL_REPORT 2장, v2_blind_review_key.json)과 이미 정답을 본 사람(v3 판정·교차 확인)
ORIGINAL = {**{i: "surf7978" for i in range(1, 9)}, **{i: "곽호준(kwak317)" for i in range(9, 16)},
            **{i: "하주성" for i in (31, 32, 33, 37, 38)}, **{i: "윤태현" for i in (34, 35, 36, 39, 40)}}
SEEN = {i: {"곽호준(kwak317)"} for i in ORIGINAL}
for i in (2, 10, 14, 33, 38):
    SEEN[i].add("하주성")
RATERS = ("surf7978", "곽호준(kwak317)", "하주성", "윤태현")


def _grams(text):
    s = re.sub(r"\s+", "", text)
    return {s[i:i + 8] for i in range(len(s) - 7)} or {s}


def _near(a, b):
    shared = len(a & b)
    return shared and shared >= 0.5 * min(len(a), len(b))


def _quote(text):
    text = CTRL.sub(" ", text).replace("\r", "")
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS] + " …(이하 생략)"
    return "\n".join("> " + line for line in text.split("\n"))


def _where(c):
    page = c.get("page_start") or c.get("page")
    return c["source_path"].split("/")[-1] + (f", {page}쪽" if page not in (None, "") else "")


def _frozen(path):
    frozen = json.loads((path.parent / "FROZEN.json").read_text(encoding="utf-8"))[path.name]
    if sha256_utf8_lf(path) != frozen["sha256"]:
        raise ValueError(f"FROZEN_DATASET_MISMATCH: {path.name}")
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--sheet", required=True, type=Path)
    ap.add_argument("--key", required=True, type=Path)
    args = ap.parse_args()
    rnd = random.Random(SEED)
    chunks = load_chunks(CHUNKS)
    by_id = {c["chunk_id"]: c for c in chunks}
    grams = {}
    bm25 = BM25(chunks)
    rows = [r for r in _frozen(V2) if r["kind"] == "relevant"]
    equivalents = {r["id"]: {e["chunk_id"] for g in r["gold_groups"] for e in g["equivalents"]}
                   for r in _frozen(V3) if r["kind"] == "relevant"}
    pool = [c["chunk_id"] for c in chunks if len(c["text"]) >= 300]

    def g(cid):
        if cid not in grams:
            grams[cid] = _grams(by_id[cid]["text"])
        return grams[cid]

    def allowed(cid, row, items):
        gold = row["gold_chunks"]
        return (cid in by_id and cid not in items and cid not in gold
                and cid not in equivalents.get(row["id"], set())
                and not any(_near(g(cid), g(x)) for x in gold))

    questions, key = [], {}
    for row in rows:
        items = {cid: "gold" for cid in row["gold_chunks"]}
        added = 0
        for cid, _ in bm25.search(row["input"], 30):
            if added == BM25_NEGATIVES:
                break
            if allowed(cid, row, items):
                items[cid] = "bm25_negative"
                added += 1
        neighbours = []
        for gold in row["gold_chunks"]:
            doc, n = ID.match(gold).groups()
            neighbours += [f"{doc}-c{int(n) + d:05d}" for d in (-1, 1)]
        neighbours = [cid for cid in neighbours if allowed(cid, row, items)]
        if neighbours:
            items[rnd.choice(neighbours)] = "adjacent_negative"
        if rnd.random() < CONTROL_RATE:
            gold_docs = {by_id[x]["doc_id"] for x in row["gold_chunks"]}
            while True:
                cid = rnd.choice(pool)
                if by_id[cid]["doc_id"] not in gold_docs and allowed(cid, row, items):
                    items[cid] = "control"
                    break
        order = list(items)
        rnd.shuffle(order)
        questions.append((row, order, items))
    rnd.shuffle(questions)

    out = [HEADER, _eligibility(), RULES]
    no = 0
    for qi, (row, order, items) in enumerate(questions, 1):
        out.append(f"\n---\n\n## 문항 Q{qi:02d} (평가셋 #{row['id']})\n\n**질문:** {row['input']}\n")
        for cid in order:
            no += 1
            sheet_no = f"C{no:03d}"
            out.append(f"\n### 후보 {sheet_no} `{cid}` — {_where(by_id[cid])}\n\n{_quote(by_id[cid]['text'])}\n\n"
                       "| 판정 (정답/부분/아님) | 이유 |\n|---|---|\n| | |\n")
            key[sheet_no] = {"qid": row["id"], "chunk_id": cid, "origin": items[cid],
                             "is_gold": items[cid] == "gold"}
        out.append("\n**이 문항에서 후보 밖에서 찾은 정답 청크 ID(있으면):** \n")
    args.sheet.write_text("".join(out), encoding="utf-8")
    counts = {}
    for item in key.values():
        counts[item["origin"]] = counts.get(item["origin"], 0) + 1
    args.key.write_text(json.dumps({
        "note": "판정 완료 전 열람 금지. 시트 후보 번호의 정답 여부와 출처",
        "seed": SEED, "dataset_v2_sha256": sha256_utf8_lf(V2), "chunks_sha256": sha256_utf8_lf(CHUNKS),
        "counts": counts, "items": key,
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print("문항", len(questions), "후보", no, counts)


def _eligibility():
    lines = ["\n## 판정자 배정\n",
             "원래 정답을 정한 사람과 이미 정답을 본 사람은 그 문항을 판정하지 않습니다. "
             "아래 \"가능\" 중에서 문항마다 한 명을 정해 시트 사본에 적어 주세요. "
             "표에 없더라도 정답 목록(`evals/dataset_v2.jsonl`의 `gold_chunks`, v3 판정 시트)을 본 적이 있으면 그 문항은 맡지 않습니다.\n",
             "| 평가셋 # | 원래 판정 | 이미 정답을 봄 | 판정 가능 |", "|---|---|---|---|"]
    for i in sorted(ORIGINAL):
        seen = SEEN[i] | {ORIGINAL[i]}
        ok = [r for r in RATERS if r not in seen]
        lines.append(f"| {i} | {ORIGINAL[i]} | {', '.join(sorted(SEEN[i] - {ORIGINAL[i]})) or '-'} | {', '.join(ok)} |")
    lines.append("\n배정 제안(팀이 바꿔도 됨): 하주성 #1·3–9·11–13·34–36·39·40(16문항), "
                 "윤태현 #2·10·14·15·31–33·37·38(9문항). surf7978은 다른 판정자가 못 맡는 문항을 대신 맡습니다.")
    return "\n".join(lines) + "\n"


HEADER = """# 평가셋 v2 정답 청크 가림 재판정 시트

- 판정자:
- 판정일:
- 대상: 동결 `evals/dataset_v2.jsonl`(sha256 `d7f889cc…`)의 관련 25문항. 시트의 문항·후보 순서는 무작위입니다.
- 목적: 원래 정답 판정과 따로 판정해 **판정자 간 일치율**을 잽니다. 결과가 달라도 동결본은 고치지 않고, 차이는 기록으로 남깁니다.
"""

RULES = """
## 판정 방법

각 후보 청크가 **이 질문에 답하는 근거**인지 판정합니다. 기대 답은 일부러 보여 주지 않습니다. 질문만 보고 판단하세요.

| 판정 | 뜻 |
|---|---|
| **정답** | 질문이 묻는 핵심 내용이 이 청크 안에 문장·표·코드로 직접 있다. 답이 여러 청크에 나뉘어 있으면 그중 필요한 청크도 정답 |
| **부분** | 질문과 관련 있지만 핵심이 아니거나 일부만 있다(빠진 내용을 이유 칸에) |
| **아님** | 주제만 비슷하거나, 다른 언어·대상·기준·시점이다 |

- 질문이 판본이나 시점을 지정했으면(예: 2024.10 안내서) 다른 판의 기준값은 **아님**입니다.
- 정답이 하나도 없어 보이면 원문(`data/chunks.jsonl`)에서 찾아 문항 끝 칸에 청크 ID를 적어 주세요.
- 후보에는 정답 청크, 비슷하지만 정답이 아닌 청크, **무관한 대조 청크**가 섞여 있습니다. 문항마다 정답 개수는 정해져 있지 않습니다.

## 지킬 것

- 판정이 끝날 때까지 `evals/v2_gold_recheck_key.json`(정답표), `evals/dataset_v2.jsonl`·`dataset_v3.jsonl`, `EVAL_REPORT.md`, 측정 결과를 열지 않습니다. 이미 봤다면 해당 문항 이유 칸에 적어 주세요.
- 다른 판정자와 상의하지 않습니다.
- 청크 본문은 2,000자에서 잘랐습니다. 판단이 어려우면 `data/chunks.jsonl`이나 원본 문서를 확인하세요.
- 다 적으면 `python -m evals.score_v2_gold_recheck --sheet <채운 시트> --key <정답표> --output <결과 jsonl>`로 일치율을 계산합니다.
"""


if __name__ == "__main__":
    main()
