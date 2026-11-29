"""정답 근거(주 지표)와 근거 요소(보조 지표)를 같은 규칙으로 집계한다. 비공식 결과용, 외부 호출 없음.

사용: python3 score_aux.py results_graph/d5_multi_20261106_082544_r*.jsonl [...]

규칙 (2026-11-06 고정):
- 대상: 동결 v2(`d7f889cc`)의 관련 25문항. 답변 상태와 무관하게 최종 인용(`citation_ids`)만 본다. 거절·오류는 인용이 없으므로 실패.
- 정답 근거(주): 인용 ∩ `gold_chunks` ≠ ∅.
- 근거 요소 전부(보조 1): `evidence_groups`의 모든 요소에서 인용 ∩ `any_of` ≠ ∅.
- 근거 요소 비율(보조 2): 문항별 충족 요소 수 / 요소 수의 25문항 평균.
- 지표 차이 문항: 근거 요소는 전부 채웠지만 정답 근거는 실패한 문항. 지표 탓 실패 후보로 따로 보고한다.
- 근거 인정(보조 3, 2026-11-10 추가): 정답 근거 또는 근거 요소 전부 = 정답 근거 + 지표 차이 문항 수.
  근거 지표이지 답 정확성 지표가 아니다. 사전 등록: 보조지표_근거인정_사전등록_20261110.md
- 근거 인정(보완안, 참고): any_of_supplement_draft.json의 추가 청크를 더한 any_of로 계산한 근거 인정.
  동결본을 바꾸지 않은 다음 동결 검토용 참고값이며 판정에 쓰지 않는다.
주 지표와 데이터셋은 바꾸지 않는다. 보조 지표로 판정 규칙을 대신하지 않는다.
"""
import copy
import json
import sys
from pathlib import Path

DATASET = Path("/Users/kkwakbab/Sync/Kwak/proj3-freeze-v2/evals/dataset_v2.jsonl")
SUPPLEMENT = Path(__file__).resolve().parent / "any_of_supplement_draft.json"


def supplemented(data: dict) -> dict:
    """동결본 복사본에 보완안 any_of를 더한다. 원본 data는 바꾸지 않는다."""
    out = copy.deepcopy(data)
    for a in json.loads(SUPPLEMENT.read_text(encoding="utf-8"))["additions"]:
        group = out[a["id"]]["evidence_groups"][a["group_index"]]
        assert group["claim"] == a["claim"], a
        group["any_of"] = list(dict.fromkeys(group["any_of"] + a["add_any_of"]))
    return out


def score(path: Path, data: dict) -> dict:
    rows = [json.loads(line) for line in path.open(encoding="utf-8")]
    meta = rows[0]
    assert meta.get("dataset_sha256", "").startswith("d7f889cc"), path
    cases = {c["id"]: c for c in rows[1:] if c.get("record_type") == "case_result"}
    rel = [i for i in sorted(data) if data[i]["kind"] == "relevant" and i in cases]
    gold = full = 0
    ratio = 0.0
    gap = []
    for i in rel:
        cited = set(cases[i].get("citation_ids") or [])
        g = bool(cited & set(data[i]["gold_chunks"]))
        groups = data[i]["evidence_groups"]
        hit = sum(bool(cited & set(x["any_of"])) for x in groups)
        gold += g
        full += hit == len(groups)
        ratio += hit / len(groups)
        if hit == len(groups) and not g:
            gap.append(i)
    return {"file": path.name, "n": len(rel), "gold": gold, "groups_full": full, "evidence_ok": gold + len(gap),
            "groups_ratio": round(ratio / len(rel), 3) if rel else None, "metric_gap": gap}


def main() -> None:
    data = {json.loads(l)["id"]: json.loads(l) for l in DATASET.open(encoding="utf-8")}
    sup = supplemented(data)
    print("파일 | 관련 | 정답 근거 | 근거 인정 | 근거 인정(보완안, 참고) | 근거 요소 전부 | 요소 비율 | 요소만 충족(지표 차이)")
    for p in sys.argv[1:]:
        r = score(Path(p), data)
        s = score(Path(p), sup)
        print(f"{r['file']} | {r['n']} | {r['gold']} | {r['evidence_ok']} | {s['evidence_ok']} | {r['groups_full']} | {r['groups_ratio']} | {r['metric_gap']}")


if __name__ == "__main__":
    main()
