"""Deterministic, form-owned rules. Missing information never implies success."""
from .sources import questions
from .store import content_hash, digest, now
from .policy import POLICY, missing, present, value_at

RULES = POLICY
CONFIRMED, NEEDS, UNKNOWN, NA = "확인 완료", "보완 필요", "미확인", "해당 없음"


def approved(state):
    return any(not missing("approval", a) and a["content_hash"] == content_hash(state) for a in state["approvals"])


def inspect(state, version, actor):
    finding, proposal, actual = state["finding"], state["proposal"], state["actual"]
    retrieval = state["retrieval"] or {}
    sources = {s["id"]: s for s in retrieval.get("sources", [])}
    cited = [sources[i] for i in (proposal or {}).get("citation_ids", []) if i in sources]
    retest = state["retests"][-1] if state["retests"] else None
    current_test = bool(actual and retest and actual["code_hash"] == retest["target_hash"] and actual["code_version"] == retest["target_version"])
    checks = {}
    def set_check(key, status, reason): checks[key] = (status, reason)
    pending_questions = questions(state["environment"], finding)
    set_check("environment", NEEDS if pending_questions else CONFIRMED, " / ".join(pending_questions) or "기술 버전과 프로젝트 조건이 입력되어 있습니다. 호환성 검증을 의미하지 않습니다.")
    set_check("finding", NEEDS if missing("finding", finding) else CONFIRMED, "최초 지적사항 필수 내용 누락" if missing("finding", finding) else "최초 지적사항 등록됨")
    set_check("proposal", NEEDS if missing("proposal", proposal) else CONFIRMED, "수정안 필수 내용 누락" if missing("proposal", proposal) else "수정 이유·조건·코드·적용 이유가 등록됨")
    current_proposal = bool(proposal and proposal["environment_hash"] == digest(state["environment"]) and proposal["finding_hash"] == digest(finding) and proposal["retrieval_id"] == retrieval.get("id"))
    set_check("proposal_current", CONFIRMED if current_proposal else NEEDS, "현재 입력 조건과 일치" if current_proposal else "현재 환경·지적사항·검색 결과에 대한 수정안 확인이 필요합니다.")
    def source_incomplete(source):
        locations = POLICY["source_locations"].get(source["format"], POLICY["source_locations"]["default"])
        if source.get("visibility") == "project_private":
            locations = [p for p in locations if p != "source_url"]  # Authenticated snapshot endpoint is the source.
        return missing("source", source) or any(not present(value_at(source, path)) for path in locations)
    incomplete = [s["id"] for s in cited if source_incomplete(s)]
    set_check("sources", NEEDS if not cited else UNKNOWN if incomplete else CONFIRMED, "인용한 근거가 없습니다." if not cited else "출처 메타데이터 미확인: " + ", ".join(incomplete) if incomplete else "검색된 ID와 출처·판본·형식별 원문 위치가 연결됨. 의미 적합성은 별도 검사합니다.")
    reviews = {r["citation_id"]: r for r in state["citation_reviews"] if r["proposal_hash"] == digest(proposal)}
    supported = bool(cited) and all(reviews.get(s["id"], {}).get("supports_claim") is True for s in cited)
    rejected = any(reviews.get(s["id"], {}).get("supports_claim") is False for s in cited)
    set_check("semantic", CONFIRMED if supported else NEEDS if rejected else UNKNOWN, "담당자가 현재 수정 주장과 원문 사이의 적용 이유를 검토함" if supported else "인용 ID 존재와 의미 적합성은 별개입니다. 적합성이 미확인 또는 부적합입니다.")
    set_check("actual", NEEDS if missing("actual", actual) else CONFIRMED, "실제 수정 필수 내용 누락" if missing("actual", actual) else "실제 코드의 서버 계산 해시 등록됨")
    current_actual = bool(actual and current_proposal and actual["proposal_hash"] == digest(proposal) and actual["environment_hash"] == digest(state["environment"]) and actual["finding_hash"] == digest(finding))
    set_check("actual_current", CONFIRMED if current_actual else NEEDS, "등록 당시 수정안·환경과 일치" if current_actual else "현재 수정안·환경에 대응하는 실제 수정 코드인지 확인이 필요합니다.")
    set_check("retest", NEEDS if missing("retest", retest) else CONFIRMED, "재검사 기록·증빙 필수 내용 누락" if missing("retest", retest) else "수행 기록과 첨부가 등록됨. 검사 성공을 의미하지 않습니다.")
    set_check("retest_target", NA if not retest else CONFIRMED if current_test else NEEDS, "재검사 미등록으로 대상 대조 불가" if not retest else "현재 코드 버전·해시와 일치" if current_test else "검사 대상 버전 또는 해시가 현재 코드와 다릅니다.")
    set_check("provenance", UNKNOWN, "사용자 제공·미검증 증빙입니다. 시스템 자동 재검사는 연결 전입니다." if retest else "재검사 수행 여부 미확인")
    completed = actual and actual["claimed_status"] == "COMPLETED"
    set_check("completed", NEEDS if completed and (not current_test or not retest or retest["result"] != "PASSED") else UNKNOWN if completed else NA,
              "조치 완료로 기재했지만 현재 코드의 재검사 성공·검증 근거가 부족합니다." if completed else "조치 완료로 기재하지 않았습니다.")
    set_check("approval", CONFIRMED if approved(state) else NEEDS, "현재 내용에 대한 담당자 승인 있음" if approved(state) else "승인이 없거나 승인 이후 내용이 바뀌어 재승인이 필요합니다.")
    set_check("unknowns", UNKNOWN if not proposal or proposal.get("unknowns", "").strip() else CONFIRMED,
              (proposal or {}).get("unknowns") or ("수정안 미등록" if not proposal else "추가 미확인 사항 기재 없음. 다른 검사 항목은 별도로 적용됩니다."))
    items = [{**rule, "status": checks[rule["id"]][0], "reason": checks[rule["id"]][1]} for rule in RULES["rules"]]
    return {"ruleset": RULES["id"], "rules_hash": digest(RULES), "target_version": version, "target_content_hash": content_hash(state),
            "performed_at": now(), "performed_by": actor, "method": "SYSTEM_EXECUTED", "scope": "SUBMISSION_COMPLETENESS_ONLY",
            "items": items, "ready": all(i["status"] in (CONFIRMED, NA) for i in items), "disclaimer": RULES["disclaimer"]}
