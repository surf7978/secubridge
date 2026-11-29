"""단일 대 멀티 v2 결과 자동 채점 (사전 등록 규칙). 외부 호출 없음.

사용: python evals/score_single_multi_v2.py  → evals/results/single_multi_v2_20261111/ 아래 sm_v2_*_r*.jsonl 전부 집계
"""
import json
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DATA = {json.loads(l)["id"]: json.loads(l) for l in open(ROOT / "evals/dataset_v2.jsonl", encoding="utf-8")}


def load(path):
    meta, cases, summ = None, [], None
    for line in open(path, encoding="utf-8"):
        r = json.loads(line)
        kind = r.get("record_type")
        if kind == "run_metadata":
            meta = r
        elif kind == "case_result":
            cases.append(r)
        elif kind == "run_summary":
            summ = r
    return meta, cases, summ


def label(case):
    row = DATA[case["id"]]
    answered = case.get("final_status") == "pending_approval" and not case.get("error_type")
    if row["kind"] == "relevant":
        if case.get("error_type"):
            return "오류"
        if not answered:
            return "과잉 거절"
        gold = set(row.get("gold_chunks") or [])
        return "정답 근거" if gold & set(case.get("citation_ids") or []) else "오답 근거"
    if case.get("error_type"):
        return "오류"
    return "환각 위험" if answered else "올바른 거절"


def route_class(case):
    """조건 B의 Supervisor 선택 분류 (fix_plan만)."""
    if case["task"] != "fix_plan":
        return None
    if case.get("error_type"):
        return "오류"
    if case.get("evidence_sufficient") is not True:
        return "검색 단계 차단"
    st = case.get("multi_agent_status")
    if st != "success":
        return f"실행 실패({case.get('multi_agent_error_type') or st})"
    reason = (case.get("multi_agent_route") or {}).get("reason")
    if reason == "NO_APPLICABLE_REQUIREMENT":
        return "오분류(조치 경로 누락)"
    return f"정상({reason})"


def main():
    files = sorted((HERE / "results").glob("single_multi_v2_20261111/sm_v2_*_r*.jsonl"))
    table, per_case, routes = {}, {}, {}
    for f in files:
        meta, cases, summ = load(f)
        mode = meta["orchestration_mode"]
        run = f.stem.rsplit("_", 1)[1]
        cnt = {k: 0 for k in ["정답 근거", "오답 근거", "과잉 거절", "올바른 거절", "환각 위험", "오류"]}
        fix = {k: 0 for k in cnt}
        for c in cases:
            lab = label(c)
            cnt[lab] += 1
            if c["task"] == "fix_plan":
                fix[lab] += 1
            per_case.setdefault(c["id"], {}).setdefault(mode, []).append(lab)
            if mode == "g4_multi_agent":
                rc = route_class(c)
                if rc:
                    routes.setdefault(c["id"], []).append((run, rc, (c.get("multi_agent_route") or {}).get("subagents")))
        elapsed = [c.get("graph_elapsed_s") or 0 for c in cases]
        table[(mode, run)] = {
            "all": cnt, "fix": fix,
            "cost": summ and summ.get("provider_cost_usd"),
            "attempts": summ and summ.get("provider_attempts"),
            "tokens": summ and summ.get("provider_total_tokens"),
            "fix_attempts": sum(c["usage"].get("attempts", 0) for c in cases if c["task"] == "fix_plan"),
            "fix_cost": round(sum((q.get("cost_usd") or 0) for c in cases if c["task"] == "fix_plan" for q in c["usage"].get("requests", [])), 6),
            "fix_elapsed_median": statistics.median([c["graph_elapsed_s"] for c in cases if c["task"] == "fix_plan" and c.get("graph_elapsed_s")] or [0]),
            "elapsed_median": statistics.median(elapsed),
            "official": summ and summ.get("official_evaluation"),
            "stop": summ and summ.get("stop_reason"),
            "commit": meta.get("git_commit"), "model": meta.get("model_id"),
            "runner_sha256": meta.get("runner_sha256"),
        }
    out = {"runs": {f"{m}|{r}": v for (m, r), v in sorted(table.items())},
           "per_case": per_case, "routes": routes}
    json.dump(out, sys.stdout, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
