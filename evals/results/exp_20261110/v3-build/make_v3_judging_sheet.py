"""v3 정답 묶음 사람 판정용 가림 시트 생성. API 호출 없음, 고정 시드.

판정 대상(가림: 출처 구분·AI 초안 여부·시스템 인용 여부를 시트에 적지 않음):
- v3 초안 `equivalents`(v2 any_of에서 온 AI 초안)
- v3 초안 `candidates`(near_dup, 채점 미반영)
- 팀 제안 #14(`doc-0698-c00005`, `c00031`, `c00034`), #31(`doc-0691-c00570`, `c00571`, `doc-0693-c00692`)
- 대조 청크: 무관할 것으로 보이는 무작위 청크(판정이 후한지 재기 위함)
정답표는 `v3_judging_key.json`에 따로 둔다. 판정자는 열지 않는다.

    python3 -I evals/make_v3_judging_sheet.py
"""
import json, random, re
from pathlib import Path

EV = Path(__file__).resolve().parent
CHUNKS = Path("/Users/kkwakbab/Sync/Kwak/proj3-snap-8051691/data/chunks.jsonl")
SEED = 20261110
CONTROL_RATE = 0.2
MAX_CHARS = 2000
PROPOSALS = {14: ["doc-0698-c00005", "doc-0698-c00031", "doc-0698-c00034"],
             31: ["doc-0691-c00570", "doc-0691-c00571", "doc-0693-c00692"]}


CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def quote(text):
    text = CTRL.sub(" ", text)
    t = text if len(text) <= MAX_CHARS else text[:MAX_CHARS] + " …(이하 생략)"
    return "\n".join("> " + (line if line.strip() else "") for line in t.replace("\r", "").split("\n"))


def where(c):
    p = c.get("page_start") or c.get("page")
    return f"{c['source_path'].split('/')[-1]}" + (f", {p}쪽" if p not in (None, "", "None") else "")


def main():
    rnd = random.Random(SEED)
    chunks = {}
    for l in open(CHUNKS, encoding="utf-8"):
        c = json.loads(l)
        chunks.setdefault(c["chunk_id"], c)
    rows = [r for r in map(json.loads, open(EV / "dataset_v3.draft.jsonl", encoding="utf-8")) if r["kind"] == "relevant"]
    pool = [cid for cid, c in chunks.items() if len(c["text"]) >= 300]
    questions, key = [], {}
    for r in rows:
        items = {}
        for g in r["gold_groups"]:
            for e in g["equivalents"]:
                items.setdefault(e["chunk_id"], {"origin": "v2_any_of", "draft_group": g["canonical"]})
            for e in g["candidates"]:
                if e["status"] == "candidate":
                    items.setdefault(e["chunk_id"], {"origin": "near_dup", "draft_group": g["canonical"], "containment": e["containment"]})
        for cid in PROPOSALS.get(r["id"], []):
            assert cid in chunks, cid
            items.setdefault(cid, {"origin": "team_proposal"})
        if not items:
            continue
        gold_docs = {chunks[g]["doc_id"] for g in r["gold_chunks"]}
        n_ctrl = sum(rnd.random() < CONTROL_RATE for _ in items)
        while n_ctrl:
            cid = rnd.choice(pool)
            if cid not in items and cid not in r["gold_chunks"] and chunks[cid]["doc_id"] not in gold_docs:
                items[cid] = {"origin": "control"}
                n_ctrl -= 1
        order = list(items)
        rnd.shuffle(order)
        questions.append((r, order))
        for cid in order:
            key[f"{r['id']}:{cid}"] = items[cid]
    rnd.shuffle(questions)

    out = [HEADER]
    no = 0
    for qi, (r, order) in enumerate(questions, 1):
        out.append(f"\n---\n\n## 문항 Q{qi:02d} (평가셋 #{r['id']})\n\n**질문:** {r['input']}\n\n**기대 답:** {r['expected']}\n")
        for gi, g in enumerate(r["gold_chunks"], 1):
            out.append(f"\n**정답 청크 G{gi}** `{g}` — {where(chunks[g])}\n\n{quote(chunks[g]['text'])}\n")
        for cid in order:
            no += 1
            out.append(f"\n### 후보 C{no:03d} `{cid}` — {where(chunks[cid])}\n\n{quote(chunks[cid]['text'])}\n\n"
                       f"| 대신하는 정답 (G1/G2…/없음) | 판정 (인정/부분/불인정) | 이유 (기준 번호 1~5) | 판정자 |\n|---|---|---|---|\n| | | | |\n")
            key[f"{r['id']}:{cid}"]["sheet_no"] = f"C{no:03d}"
    out.append(ELEMENT_38)
    (EV / "v3_judging_sheet.md").write_text("".join(out), encoding="utf-8")
    counts = {}
    for v in key.values():
        counts[v["origin"]] = counts.get(v["origin"], 0) + 1
    (EV / "v3_judging_key.json").write_text(json.dumps({"seed": SEED, "counts": counts, "items": key}, ensure_ascii=False, indent=1), encoding="utf-8")
    print("문항", len(questions), "후보", no, counts)


HEADER = """# 평가셋 v3 정답 묶음 판정 시트

- 판정자:
- 판정일:
- 대상: `evals/dataset_v3.draft.jsonl`(동결 v2 `d7f889cc` 문항 그대로, 미동결 초안)

## 무엇을 판정하나

각 **후보 청크**가 **정답 청크 하나를 통째로 대신해** 그 질문의 근거가 될 수 있는지 봅니다. 대신할 수 있으면 그 후보는 해당 정답 청크와 같은 "정답 묶음"에 들어가, 검색에서 후보를 찾아도 정답을 찾은 것으로 칩니다.

- **인정:** 정답 청크가 담은 근거를 후보가 모두 담음
- **부분:** 일부만 담음(어느 부분이 빠졌는지 이유 칸에 적기). 묶음에는 넣지 않고 근거 요소 판정에 참고합니다
- **불인정:** 주제만 같거나 다른 대상·기준·시점

## 판정 기준 (v3 설계안 2.1)

1. **직접성:** 필요한 내용이 후보 안에 문장·표·코드 주석으로 직접 있음. 추론이 필요하면 불인정
2. **완전성:** 정답 청크의 근거를 잘라 일부만 담지 않음
3. **적용성:** 질문의 언어·플랫폼·기준·시점에 맞음(예: Java 질문에 다른 언어 코드만 있으면 불인정, 구판의 다른 기준값은 불인정)
4. **효력:** 법령·고시 원문인지, 공식 가이드인지, 재게시본인지는 이유 칸에 따로 적기(인정 여부와 별개)
5. **독립성:** 시스템이 그 청크를 썼는지, 답이 그럴듯한지는 근거가 아님

## 지킬 것

- 이 시트에는 후보가 어디서 왔는지(AI 초안, 자동 탐색, 팀 제안, 대조용)를 적지 않았습니다. 일부는 **일부러 넣은 무관한 대조 청크**입니다.
- `evals/v3_judging_key.json`(정답표), 측정 결과, 원문 대조 문서는 판정이 끝날 때까지 열지 않습니다.
- 문항과 후보 순서는 무작위입니다. 청크 본문은 2,000자에서 잘랐으니, 판단이 어려우면 `data/chunks.jsonl`이나 원본 문서를 확인하세요.
- 판정자 2명이 각자 다른 파일 사본에 적고, 다른 판정은 조정자가 정합니다(팀 인원상 어려우면 1명 판정 + 다른 1명이 20% 교차 확인, 그 사실을 기록).
"""

ELEMENT_38 = """
---

## 근거 요소 판정: 평가셋 #38 (팀 제안 3)

**질문:** 로그인 사용자의 설정을 바꾸는 웹 요청이 위조되지 않도록 서버에서 어떤 검증을 해야 하나요?

**기대 답:** 서버가 생성한 임의 토큰을 세션에 저장하고 입력 폼에 포함한다. 요청 처리 시 전달된 토큰과 세션의 토큰을 비교하여 일치하는 요청만 처리한다. 세션을 검증하고 중요한 변경에는 재인증을 적용한다.

**현재 근거 요소:** "요청 위조 방지 토큰의 서버 검증" 1개뿐

**제안:** "중요한 변경에 재인증 적용"을 별도 근거 요소로 추가(근거 청크 후보 `doc-0690-c00203`). 추가하면 재인증을 빠뜨린 답은 근거 인정에서 탈락합니다. 검색 묶음 지표에는 영향이 없습니다.

| 재인증을 필수 요소로 추가 (예/아니오) | 근거 청크 (`doc-0690-c00203` 외 추가할 것) | 이유 | 판정자 |
|---|---|---|---|
| | | | |
"""

if __name__ == "__main__":
    main()
