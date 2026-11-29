"""Version-specific Markdown; untrusted values only appear in fenced blocks."""
import json
import re
from .readiness import inspect
from .store import now, content_hash


def block(value):
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=2)
    longest = max((len(m[0]) for m in re.finditer(r"`+", text)), default=0)
    fence = "`" * max(3, longest + 1)
    return f"{fence}\n{text}\n{fence}\n"


def build_report(state, project_name, version, actor, report_version):
    generated_at = now()
    check = inspect(state, version, actor)
    retrieval = state["retrieval"] or {}
    citations = set((state["proposal"] or {}).get("citation_ids", []))
    linked = {"retrieval_id": retrieval.get("id"), "sources": [s for s in retrieval.get("sources", []) if s["id"] in citations]}
    decisions = state["approvals"] + [d for d in state.get("graph_decisions", []) if d["decision"] == "rejected"]
    decisions.sort(key=lambda d: d["approved_at"])
    sections = ["# 시큐브릿지 조치결과서 초안", check["disclaimer"],
                "## 출력 대상", block({"project": project_name, "report_version": report_version, "target_version": version, "content_hash": content_hash(state), "generated_at": generated_at, "generated_by": actor}),
                "## 프로젝트 환경", block(state["environment"]), "## 최초 지적사항", block(state["finding"]),
                "## LangGraph 생성 결과", block(state.get("graph_result") or {"status": "NOT_GENERATED"}),
                "## 수정 이유·적용 조건·수정 전후 코드", block(state["proposal"]),
                "## 실제 수정 내용", block(state["actual"]), "## 인용한 공식 근거와 원문 위치", block(linked),
                "## 인용 적합성 담당자 검토", block(state["citation_reviews"]),
                "## 재검사 수행·대상·결과·증빙", block(state["retests"] or {"status": "NOT_PERFORMED", "verification": "미확인"}),
                "## 검토·승인 이력", block(decisions), "## 제출 준비 검사·누락·미확인 사항", block(check),
                "## 이전 제출 준비 검사 이력", block(state["inspections"])]
    return "\n\n".join(sections), generated_at, check
