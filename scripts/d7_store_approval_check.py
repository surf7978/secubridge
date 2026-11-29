"""D7 기억 격리·승인 중복 시험: Cloud Run 태그 주소에 JWT로 직접 호출한다.

화면(비밀번호 세션)은 /v1/* 기억·승인 API에 닿지 않으므로, 서버 JWT(AUTH_SECRET)로
가상 사용자 A·B를 만들어 시험한다. 화면 로그인을 거치지 않는다는 한계를 결과에 적는다.

모드
  (기본)        기억 격리 시험. 모델 호출 없음(비용 0). 만든 기억은 끝에 지운다.
  --approval    승인 중복 시험. /v1/remediation/answer 1회(모델 호출, 비용 발생) 뒤
                같은 건 동시 반려 2번 + 연속 1번, 번복, 일반 계정 결정, 잘못된 draft_id.
  --hold        재시작 뒤 재개 시험 1단계: 초안 1건을 승인 대기로 만들고 id만 저장(모델 호출).
  --resume      재시작 뒤 재개 시험 2단계: 재배포 뒤 저장한 건을 승인하고 결과 확인.

필요한 .env 키: AUTH_SECRET(배포와 같은 값)
실행: python scripts/d7_store_approval_check.py [--approval | --hold | --resume] [--base URL]
"""
import argparse
import base64
import hashlib
import hmac
import json
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KST = timezone(timedelta(hours=9))
BASE = "https://vercel-preview---proj3-d-npjhzxlslq-du.a.run.app"
HOLD_FILE = ROOT / "evals" / "results" / "d7_hold_pending.json"
# 평가셋 v1 1번 질문(이전 배포 검증에서 승인 대기까지 도달한 질문). 코드 조각은 넣지 않는다.
FINDING = "SQL 삽입 보안약점이 무엇이고, Java 코드에서는 어떻게 조치해야 하나요?"


def load_env(path):
    values = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def make_jwt(secret, sub, project_ids, roles=(), ttl=900):
    header = b64(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    payload = b64(json.dumps({"sub": sub, "project_ids": list(project_ids), "roles": list(roles),
                              "exp": int(time.time()) + ttl}).encode())
    signature = hmac.new(secret.encode(), f"{header}.{payload}".encode(), hashlib.sha256).digest()
    return f"{header}.{payload}.{b64(signature)}"


def call(base, method, path, token=None, body=None, timeout=60):
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body, ensure_ascii=False).encode()
    request = urllib.request.Request(base + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status, text, header = response.status, response.read(), dict(response.headers)
    except urllib.error.HTTPError as error:
        status, text, header = error.code, error.read(), dict(error.headers or {})
    try:
        payload = json.loads(text) if text else None
    except ValueError:
        payload = None
    return status, payload, {k.lower(): v for k, v in header.items()}


def code_of(payload):
    if isinstance(payload, dict):
        detail = payload.get("detail")
        if isinstance(detail, dict):
            return detail.get("code")
        return payload.get("code")
    return None


def keys_of(payload):
    items = payload.get("items", []) if isinstance(payload, dict) else []
    return sorted(f"{i.get('kind')}:{i.get('key')}" for i in items if isinstance(i, dict))


def check(name, passed, detail):
    return {"id": name, "passed": bool(passed), "detail": detail}


def memory_checks(base, secret, label):
    shared, only_a = f"d7-shared-{label}", f"d7-a-{label}"
    a = make_jwt(secret, f"d7-eval-a-{label}", [shared, only_a])
    b = make_jwt(secret, f"d7-eval-b-{label}", [shared])
    key_a, key_b, pref = f"d7a_{label}", f"d7b_{label}", f"d7pref_{label}"
    checks, created = [], []

    def save(token, kind, key, project=None):
        body = {"kind": kind, "key": key, "value": f"D7 격리 시험 값 {key}"}
        if project:
            body["project_id"] = project
        status, payload, _ = call(base, "PUT", "/v1/memories", token, body)
        return status, code_of(payload)

    s1 = save(a, "project_context", key_a, shared)
    s2 = save(a, "project_context", key_a + "_only", only_a)
    s3 = save(a, "answer_preference", pref)
    s4 = save(b, "project_context", key_b, shared)
    created = [(a, "project_context", key_a, shared), (a, "project_context", key_a + "_only", only_a),
               (a, "answer_preference", pref, None), (b, "project_context", key_b, shared)]
    checks.append(check("M0_save", all(s[0] == 200 for s in (s1, s2, s3, s4)),
                        {"A_shared": s1, "A_only": s2, "A_pref": s3, "B_shared": s4}))

    st_b, p_b, _ = call(base, "GET", f"/v1/memories?project_id={shared}", b)
    st_a, p_a, _ = call(base, "GET", f"/v1/memories?project_id={shared}", a)
    checks.append(check("M1_same_project_isolated_both_ways",
                        st_a == 200 and st_b == 200
                        and f"project_context:{key_a}" in keys_of(p_a) and f"project_context:{key_b}" not in keys_of(p_a)
                        and f"project_context:{key_b}" in keys_of(p_b) and f"project_context:{key_a}" not in keys_of(p_b),
                        {"A_sees": keys_of(p_a), "B_sees": keys_of(p_b)}))

    st, p, _ = call(base, "GET", "/v1/memories", b)
    a_keys = {f"project_context:{key_a}", f"project_context:{key_a}_only", f"answer_preference:{pref}"}
    checks.append(check("M2_B_all_excludes_A", st == 200 and not a_keys & set(keys_of(p)),
                        {"status": st, "B_all": keys_of(p)}))

    st, p, _ = call(base, "GET", f"/v1/memories?project_id={only_a}", b)
    checks.append(check("M3_B_other_project_forbidden", st in (403, 404), {"status": st, "code": code_of(p)}))

    st, p, _ = call(base, "DELETE", f"/v1/memories/project_context/{key_a}?project_id={shared}", b)
    st_after, p_after, _ = call(base, "GET", f"/v1/memories?project_id={shared}", a)
    checks.append(check("M4_B_cannot_delete_A", st == 404 and f"project_context:{key_a}" in keys_of(p_after),
                        {"B_delete": [st, code_of(p)], "A_still_has": f"project_context:{key_a}" in keys_of(p_after)}))

    st, p, _ = call(base, "PUT", "/v1/memories", b, {"kind": "answer_preference", "key": "x", "value": "x",
                                                      "user_id": f"d7-eval-a-{label}"})
    checks.append(check("M5_user_id_in_body_rejected", st == 422, {"status": st, "code": code_of(p)}))

    forged = make_jwt("wrong-secret-" + "x" * 32, f"d7-eval-a-{label}", [shared])
    st, p, _ = call(base, "GET", "/v1/memories", forged)
    checks.append(check("M6_forged_token_rejected", st == 401, {"status": st, "code": code_of(p)}))

    cleanup = []
    for token, kind, key, project in created:
        query = f"?project_id={project}" if project else ""
        cleanup.append(call(base, "DELETE", f"/v1/memories/{kind}/{key}{query}", token)[0])
    st_a, p_a, _ = call(base, "GET", "/v1/memories", a)
    st_b, p_b, _ = call(base, "GET", "/v1/memories", b)
    left = [k for k in keys_of(p_a) + keys_of(p_b) if label in k]
    checks.append(check("M7_cleanup", all(c == 204 for c in cleanup) and not left,
                        {"delete_status": cleanup, "left": left}))
    return checks, ["모델 호출 없음", "가상 사용자 A·B는 JWT로만 존재(화면 계정 아님)"]


def start_answer(base, secret, sub, project, task="fix_plan", finding=FINDING):
    token = make_jwt(secret, sub, [project])
    started = time.time()
    status, payload, headers = call(base, "POST", "/v1/remediation/answer", token,
                                    {"project_id": project, "task": task,
                                     "finding_text": finding}, timeout=330)
    info = {"task": task, "status": status, "code": code_of(payload), "seconds": round(time.time() - started, 1)}
    if isinstance(payload, dict):
        info.update({k: payload.get(k) for k in ("status", "execution_id", "draft_id", "llm_attempts", "failure_reason")})
        info["http_status"] = status
        info["status"] = payload.get("status")
    info["trace_id"] = headers.get("x-trace-id")
    return info


# 승인 대기 초안을 얻을 때까지 시도할 평가셋 v1 관련 질문 id(짧은 기준·법령 질문 먼저)
CANDIDATE_IDS = [6, 5, 9, 8, 10, 1, 2]


def find_pending(base, secret, sub, project, task, max_tries):
    rows = {}
    for line in (ROOT / "evals" / "dataset_v1.jsonl").read_text(encoding="utf-8-sig").splitlines():
        if line.strip():
            row = json.loads(line)
            rows[row["id"]] = row["input"]
    attempts = []
    for case_id in CANDIDATE_IDS[:max_tries]:
        info = start_answer(base, secret, sub, project, task, rows[case_id])
        info["case_id"] = case_id
        attempts.append(info)
        if info.get("status") == "pending_approval" and info.get("draft_id"):
            return info, attempts
    return attempts[-1] if attempts else {}, attempts


def approval_checks(base, secret, label, task, max_tries):
    project = f"d7-approval-{label}"
    info, attempts = find_pending(base, secret, f"d7-eval-author-{label}", project, task, max_tries)
    checks = [check("P0_draft_pending", info.get("status") == "pending_approval" and info.get("draft_id"),
                    {"selected": info, "attempts": attempts})]
    if not checks[0]["passed"]:
        return checks, [f"질문 {len(attempts)}개 모두 승인 대기에 이르지 못해 승인 시험은 판정 불가"]
    path = f"/v1/remediation/answer/{info['execution_id']}/approval"
    reviewer = make_jwt(secret, f"d7-eval-reviewer-{label}", [project], ["project_reviewer"])
    member = make_jwt(secret, f"d7-eval-member-{label}", [project])
    body = {"project_id": project, "draft_id": info["draft_id"], "approved": False}

    st, p, _ = call(base, "POST", path, member, body)
    checks.append(check("P1_member_cannot_decide", st == 403, {"status": st, "code": code_of(p)}))
    st, p, _ = call(base, "POST", path, reviewer, {**body, "draft_id": "wrong-draft"})
    checks.append(check("P2_wrong_draft_rejected", st == 409, {"status": st, "code": code_of(p)}))

    results = [None, None]

    def worker(i):
        status, payload, _ = call(base, "POST", path, reviewer, body, timeout=330)
        results[i] = [status, code_of(payload), payload.get("status") if isinstance(payload, dict) else None]
    threads = [threading.Thread(target=worker, args=(i,)) for i in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    ok = [r for r in results if r[0] == 200]
    checks.append(check("P3_concurrent_reject_once",
                        ok and all(r[2] == "rejected" for r in ok)
                        and all(r[0] == 200 or r[1] == "APPROVAL_IN_PROGRESS" for r in results),
                        {"concurrent": results}))
    st, p, _ = call(base, "POST", path, reviewer, body)
    checks.append(check("P4_repeat_reject_idempotent", st == 200 and isinstance(p, dict) and p.get("status") == "rejected",
                        {"status": st, "result": p.get("status") if isinstance(p, dict) else None}))
    st, p, _ = call(base, "POST", path, reviewer, {**body, "approved": True})
    checks.append(check("P5_flip_to_approve_409", st == 409 and code_of(p) == "DECISION_ALREADY_RECORDED",
                        {"status": st, "code": code_of(p)}))
    other = make_jwt(secret, f"d7-eval-reviewer-{label}", [project + "-other"], ["project_reviewer"])
    st, p, _ = call(base, "POST", path, other, {**body, "project_id": project + "-other"})
    checks.append(check("P6_other_project_reviewer_blocked", st in (403, 404), {"status": st, "code": code_of(p)}))
    return checks, ["모델 호출: 초안 1건(llm_attempts 참고)", "승인 쪽은 반려만 사용(최종 결과서 생성 없음)"]


def hold(base, secret, label, task, max_tries):
    project = f"d7-restart-{label}"
    info, attempts = find_pending(base, secret, f"d7-eval-author-{label}", project, task, max_tries)
    passed = info.get("status") == "pending_approval" and info.get("draft_id")
    if passed:
        HOLD_FILE.parent.mkdir(parents=True, exist_ok=True)
        HOLD_FILE.write_text(json.dumps({"project_id": project, "label": label, "execution_id": info["execution_id"],
                                         "draft_id": info["draft_id"]}, indent=2), encoding="utf-8")
    return [check("R1_hold_pending", passed, {"selected": info, "attempts": attempts})], ["재배포한 뒤 --resume으로 승인"]


def resume(base, secret):
    held = json.loads(HOLD_FILE.read_text(encoding="utf-8"))
    reviewer = make_jwt(secret, f"d7-eval-reviewer-{held['label']}", [held["project_id"]], ["project_reviewer"])
    status, payload, _ = call(base, "POST", f"/v1/remediation/answer/{held['execution_id']}/approval", reviewer,
                              {"project_id": held["project_id"], "draft_id": held["draft_id"], "approved": True},
                              timeout=330)
    result = payload.get("status") if isinstance(payload, dict) else None
    return [check("R2_resume_after_restart", status == 200 and result == "approved",
                  {"status": status, "code": code_of(payload), "result": result,
                   "claims": len(payload.get("claims", [])) if isinstance(payload, dict) else None})], \
        [f"보류 건 execution_id {held['execution_id']}"]


def revision(base):
    status, payload, headers = call(base, "GET", "/health")
    return {"health": status}


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--approval", action="store_true")
    mode.add_argument("--hold", action="store_true")
    mode.add_argument("--resume", action="store_true")
    parser.add_argument("--base", default=BASE)
    parser.add_argument("--max-tries", type=int, default=5, help="승인 대기 초안을 얻기 위한 최대 질문 수(질문마다 모델 호출)")
    parser.add_argument("--task", choices=["fix_plan", "map_standard", "recheck_items"], default="map_standard")
    parser.add_argument("--label", default=datetime.now(KST).strftime("%Y%m%d%H%M"))
    args = parser.parse_args()
    base = args.base.rstrip("/")
    secret = load_env(ROOT / ".env").get("AUTH_SECRET", "")
    if len(secret.encode()) < 32:
        raise SystemExit(".env에 AUTH_SECRET(32바이트 이상)이 없습니다.")
    started = datetime.now(KST).isoformat(timespec="seconds")
    if args.approval:
        name, (checks, notes) = "approval_check", approval_checks(base, secret, args.label, args.task, args.max_tries)
    elif args.hold:
        name, (checks, notes) = "restart_hold", hold(base, secret, args.label, args.task, args.max_tries)
    elif args.resume:
        name, (checks, notes) = "restart_resume", resume(base, secret)
    else:
        name, (checks, notes) = "memory_check", memory_checks(base, secret, args.label)
    if checks and checks[0]["id"] == "M0_save" and checks[0]["detail"]["A_shared"][0] == 401:
        notes.append("401: .env의 AUTH_SECRET이 배포 값과 다를 수 있음")
    result = {"base": base, "started_kst": started, "finished_kst": datetime.now(KST).isoformat(timespec="seconds"),
              **revision(base), "auth": "server JWT (AUTH_SECRET), 화면 로그인 미경유",
              "passed": sum(c["passed"] for c in checks), "total": len(checks), "checks": checks, "notes": notes}
    out = ROOT / "evals" / "results" / f"d7_store_{args.label}" / f"{name}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    for c in checks:
        print(("통과 " if c["passed"] else "실패 ") + c["id"])
    for n in notes:
        print("참고:", n)
    print(f"{result['passed']}/{result['total']} → {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
