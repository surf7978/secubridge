"""평가셋 v3 초안 생성: 동결 v2 문항 그대로 + 정답 묶음(`gold_groups`).

규칙(시스템 검색·답변 결과는 입력으로 쓰지 않는다):
- 묶음은 v2 `gold_chunks`의 청크마다 하나. 정본(`canonical`)은 그 정답 청크.
- v2_any_of: v2 `evidence_groups` 중 정답 청크가 든 모든 근거 요소의 `any_of`에 함께 든 청크
  (정답 청크가 담당하는 근거 요소를 모두 담당하는 청크).
  → `equivalents`, status `ai_draft`(v2와 같은 AI 초안, 사람 판정 전). 묶음 지표 채점에 들어간다.
- near_dup: 다른 문서(doc_id)의 청크 중 정답 청크와 글자 5-gram 포함도(공백·제어문자 제거, 작은 쪽 기준) 0.5 이상.
  → `candidates`, status `candidate`. **채점에 넣지 않는다.** 사람이 승인해야 `equivalents`로 옮긴다.
  (첫 실행에서 짧은 청크·v2 기록상 제외 청크가 섞여, 결과를 본 뒤 기준값을 바꾸지 않고 채점 제외 후보로 돌렸다.)
- REJECTED: v2·v3 설계 기록에서 사람이 이미 뺀 청크는 후보에서도 `rejected_by_record`로 표시한다.
- 동결하지 않는다.

    python3 evals/build_v3_draft.py
"""
import hashlib, json, re, sys
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
V2 = PROJ / "evals" / "dataset_v2.candidate.jsonl"   # 동결 v2 정본과 같은 파일(sha256 d7f889cc…)
CHUNKS = Path("/Users/kkwakbab/Sync/Kwak/proj3-snap-8051691/data/chunks.jsonl")
OUT = PROJ / "evals" / "dataset_v3.draft.jsonl"
V2_SHA = "d7f889cca2ad68da6e5f5f824dcd45d1c69eb69356248c7e5ac21b4549b34ede"
NEAR = 0.5
# 기록상 제외: v2 판정 시트(#36 구판 "월 1회"), v3 설계안 rejected 예시(#5, #33)
REJECTED = {36: {"doc-0695-c00103", "doc-0694-c00085"}, 33: {"doc-0688-c00149"}, 5: {"doc-0750-c00073"}}
WS = re.compile(r"[\s\x00-\x1f]")


def grams(text):
    t = WS.sub("", text)
    return {t[i:i + 5] for i in range(len(t) - 4)}


def main():
    raw = V2.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == V2_SHA, "v2 해시 불일치"
    rows = [json.loads(l) for l in raw.decode("utf-8").splitlines() if l.strip()]
    chunks = {}
    for l in open(CHUNKS, encoding="utf-8"):
        c = json.loads(l)
        chunks.setdefault(c["chunk_id"], c)
    G = {cid: grams(c["text"]) for cid, c in chunks.items()}
    out, stats = [], {"groups": 0, "v2_any_of": 0, "near_dup": 0}
    for r in rows:
        r = dict(r)
        if r["kind"] != "relevant":
            r["gold_groups"] = []
            out.append(r)
            continue
        groups = []
        for g in r["gold_chunks"]:
            assert g in chunks, g
            eqs, cands = {}, {}
            covering = [set(e["any_of"]) for e in r.get("evidence_groups") or [] if g in e["any_of"]]
            if covering:
                for c in sorted(set.intersection(*covering) - {g}):
                    eqs[c] = {"chunk_id": c, "origin": "v2_any_of", "status": "ai_draft"}
            gg, gdoc = G[g], chunks[g]["doc_id"]
            for cid, cg in G.items():
                if cid == g or chunks[cid]["doc_id"] == gdoc or not cg or not gg:
                    continue
                small, large = (cg, gg) if len(cg) <= len(gg) else (gg, cg)
                score = len(small & large) / len(small)
                if score >= NEAR and cid not in eqs:
                    st = "rejected_by_record" if cid in REJECTED.get(r["id"], set()) else "candidate"
                    cands[cid] = {"chunk_id": cid, "origin": "near_dup", "status": st, "containment": round(score, 3)}
            groups.append({"canonical": g, "equivalents": sorted(eqs.values(), key=lambda e: e["chunk_id"]),
                           "candidates": sorted(cands.values(), key=lambda e: -e["containment"])})
            stats["groups"] += 1
            stats["v2_any_of"] += len(eqs)
            stats["near_dup"] += sum(e["status"] == "candidate" for e in cands.values())
            stats["rejected_by_record"] = stats.get("rejected_by_record", 0) + sum(e["status"] == "rejected_by_record" for e in cands.values())
        r["gold_groups"] = groups
        out.append(r)
    meta = {"base_dataset": "dataset_v2.jsonl", "base_sha256": V2_SHA, "status": "draft_not_frozen",
            "rules": {"v2_any_of": "정답 청크가 든 모든 근거 요소의 any_of에 함께 든 청크", "near_dup": f"다른 문서, 글자 5-gram 포함도 ≥ {NEAR}, 채점 제외 후보"}}
    OUT.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in out) + "\n", encoding="utf-8")
    (OUT.with_suffix(".meta.json")).write_text(json.dumps({**meta, "stats": stats}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(stats, "→", OUT)


if __name__ == "__main__":
    sys.exit(main())
