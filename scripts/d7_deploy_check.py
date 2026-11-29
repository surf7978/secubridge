"""D7 배포 점검: 평가용 계정 A(관리자)·B(일반)로 배포 주소의 인증·격리·오류 응답을 확인한다.

- 모델 호출 없음(비용 0). 계정 정보는 .env에서만 읽고 결과 파일에 남기지 않는다.
- 운영 DB에 쓰는 동작은 --allow-write를 줄 때만 한다(A 계정으로 시험 프로젝트 1개 생성).

필요한 .env 키: D7_ACCOUNT_A_ID, D7_ACCOUNT_A_PASSWORD, D7_ACCOUNT_B_ID,
D7_ACCOUNT_B_PASSWORD, D7_ADMIN_ACCESS_CODE

실행: python scripts/d7_deploy_check.py [--base URL] [--label 이름] [--allow-write]
"""
import argparse
import http.cookiejar
import json
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KST = timezone(timedelta(hours=9))
KEYS = ("D7_ACCOUNT_A_ID", "D7_ACCOUNT_A_PASSWORD", "D7_ACCOUNT_B_ID",
        "D7_ACCOUNT_B_PASSWORD", "D7_ADMIN_ACCESS_CODE")
SECURITY_HEADERS = ("strict-transport-security", "x-content-type-options",
                    "x-frame-options", "content-security-policy", "referrer-policy")
PROTECTED_GET = ("/api/workflow/projects", "/api/password/admin", "/api/password/admin/activity",
                 "/api/password/profile")  # /v1/*는 Vercel이 전달하지 않음(404)


def load_env(path):
    values = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


class Client:
    """계정 하나의 쿠키 세션. 리다이렉트는 따라가지 않는다."""

    def __init__(self, base):
        self.base, self.origin = base, base
        self.jar = http.cookiejar.CookieJar()

        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *args, **kwargs):
                return None
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar), NoRedirect())

    def call(self, method, path, body=None, *, same_origin=True, raw=None):
        headers = {"Accept": "application/json"}
        data = None
        if body is not None or raw is not None:
            headers["Content-Type"] = "application/json"
            data = raw if raw is not None else json.dumps(body, ensure_ascii=False).encode()
        if same_origin and method != "GET":
            headers.update({"Origin": self.origin, "X-Secubridge-Request": "1", "Sec-Fetch-Site": "same-origin"})
        request = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
        try:
            with self.opener.open(request, timeout=30) as response:
                status, header, text = response.status, dict(response.headers), response.read()
        except urllib.error.HTTPError as error:
            status, header, text = error.code, dict(error.headers or {}), error.read()
        try:
            payload = json.loads(text) if text else None
        except ValueError:
            payload = None
        return status, {k.lower(): v for k, v in header.items()}, payload, text


def code_of(payload):
    return payload.get("code") if isinstance(payload, dict) else None


def login(client, username, password, admin_code=None):
    status, _, payload, _ = client.call("POST", "/api/password/login", {"username": username, "password": password})
    result = {"login_status": status, "login_code": code_of(payload)}
    if status == 200 and admin_code is not None:
        status, _, payload, _ = client.call("POST", "/api/password/admin", {"code": admin_code})
        result.update(admin_activate_status=status, admin_activate_code=code_of(payload))
    status, _, payload, _ = client.call("GET", "/api/password/me")
    result["me_authenticated"] = bool(isinstance(payload, dict) and payload.get("authenticated"))
    if status == 200 and isinstance(payload, dict) and isinstance(payload.get("user"), dict):
        client.user_id = payload["user"].get("id")
    return result


def project_ids(payload):
    items = payload if isinstance(payload, list) else (payload or {}).get("projects", []) if isinstance(payload, dict) else []
    return [item.get("id") for item in items if isinstance(item, dict) and item.get("id")]


def check(name, passed, detail):
    return {"id": name, "passed": bool(passed), "detail": detail}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="https://secubridge-frontend.vercel.app")
    parser.add_argument("--label", default=datetime.now(KST).strftime("%Y%m%d_%H%M"))
    parser.add_argument("--allow-write", action="store_true",
                        help="A 계정으로 시험 프로젝트 1개를 만든다(운영 DB에 1행 이상 기록)")
    args = parser.parse_args()
    base = args.base.rstrip("/")
    env = load_env(ROOT / ".env")
    missing = [key for key in KEYS if not env.get(key)]
    if missing:
        raise SystemExit(".env에 없는 키: " + ", ".join(missing))

    started = datetime.now(KST).isoformat(timespec="seconds")
    checks, notes = [], []
    anon, a, b = Client(base), Client(base), Client(base)

    # D2 비로그인: 보호 경로 401, me는 미인증
    status, headers, payload, _ = anon.call("GET", "/api/password/me")
    anon_results = {"/api/password/me": [status, bool(isinstance(payload, dict) and payload.get("authenticated"))]}
    for path in PROTECTED_GET:
        status, _, payload, _ = anon.call("GET", path)
        anon_results[path] = [status, code_of(payload)]
    checks.append(check("D2_anonymous_401",
                        anon_results["/api/password/me"][1] is False
                        and all(v[0] == 401 for k, v in anon_results.items() if k != "/api/password/me"),
                        anon_results))

    # D7 보안 헤더(첫 응답 기준)
    present = {name: name in headers for name in SECURITY_HEADERS}
    checks.append(check("D7_security_headers",
                        present["strict-transport-security"] and present["x-content-type-options"], present))

    # D1 로그인(A는 관리자 코드까지)
    a_login = login(a, env["D7_ACCOUNT_A_ID"], env["D7_ACCOUNT_A_PASSWORD"], env["D7_ADMIN_ACCESS_CODE"])
    b_login = login(b, env["D7_ACCOUNT_B_ID"], env["D7_ACCOUNT_B_PASSWORD"])
    checks.append(check("D1_login_two_accounts",
                        a_login["me_authenticated"] and b_login["me_authenticated"]
                        and a_login.get("admin_activate_status") == 200
                        and getattr(a, "user_id", None) and getattr(b, "user_id", None)
                        and a.user_id != b.user_id,
                        {"A": a_login, "B": b_login, "distinct_user_id": getattr(a, "user_id", 1) != getattr(b, "user_id", 1)}))
    if not (a_login["me_authenticated"] and b_login["me_authenticated"]):
        notes.append("로그인 실패로 D3~D5를 건너뜀")
    else:
        # D5 관리자 권한 판정: A는 관리자(403이 아님), B는 403. 관리자 경로가 실제로 동작하는지는 D5b로 따로 본다.
        admin_paths = ("/api/password/admin/activity",)
        a_admin, b_admin = {}, {}
        for p in admin_paths:
            status, _, payload, _ = a.call("GET", p)
            a_admin[p] = [status, code_of(payload)]
            status, _, payload, _ = b.call("GET", p)
            b_admin[p] = [status, code_of(payload)]
        flags = {}
        for name, client in (("A", a), ("B", b)):
            _, _, payload, _ = client.call("GET", "/api/password/admin")
            flags[name] = payload.get("admin") if isinstance(payload, dict) else None
        checks.append(check("D5_admin_authorization",
                            flags["A"] is True and flags["B"] is False
                            and all(v[0] != 403 for v in a_admin.values()) and all(v[0] == 403 for v in b_admin.values()),
                            {"A": a_admin, "B": b_admin, "admin_flag": flags}))
        checks.append(check("D5b_admin_route_works", all(v[0] == 200 for v in a_admin.values()), {"A": a_admin}))
        # 503 원인 확인용: before 값을 주면 SQL의 `%s IS NULL` 매개변수 타입이 정해진다.
        status, _, payload, _ = a.call("GET", "/api/password/admin/activity?before=2147483647")
        checks.append(check("D5c_admin_activity_with_before", status == 200,
                            {"A_with_before": [status, code_of(payload)]}))

        # D3·D4 계정 간 프로젝트 격리
        status, _, payload, _ = a.call("GET", "/api/workflow/projects")
        a_projects = project_ids(payload)
        detail = {"A_list_status": status, "A_list_code": code_of(payload), "A_project_count": len(a_projects)}
        target = a_projects[0] if a_projects else None
        if args.allow_write and not target:
            status, _, payload, _ = a.call("POST", "/api/workflow/projects",
                                           {"name": "D7 격리 점검 " + args.label, "approval_policy": "OWNER_ONLY"})
            target = payload.get("id") if isinstance(payload, dict) else None
            detail.update(A_create_status=status, A_create_code=code_of(payload))
            notes.append(f"시험 프로젝트 생성 요청: HTTP {status}" + (" (생성됨)" if target else f" (실패 {code_of(payload)})"))
        if not target:
            checks.append(check("D3_cross_account_project", False, {**detail, "skipped": "A 프로젝트 없음"}))
        else:
            status_b, _, payload_b, _ = b.call("GET", f"/api/workflow/projects/{target}")
            status_src, _, payload_src, _ = b.call("GET", f"/api/workflow/projects/{target}/sources/x")
            status_b_list, _, payload_b_list, _ = b.call("GET", "/api/workflow/projects")
            detail.update(B_read_A_project=[status_b, code_of(payload_b)],
                          B_read_A_source=[status_src, code_of(payload_src)],
                          B_list_status=status_b_list,
                          A_project_in_B_list=target in project_ids(payload_b_list))
            checks.append(check("D3_cross_account_project",
                                status_b in (403, 404) and status_src in (403, 404), detail))
            checks.append(check("D4_B_list_excludes_A", status_b_list == 200 and target not in project_ids(payload_b_list),
                                {"B_list_status": status_b_list, "A_project_in_B_list": detail["A_project_in_B_list"]}))

    # D6 오류 응답: 형식 오류·출처 위반에 스택 트레이스·입력값 없음
    marker = "D7MARKER_" + args.label
    samples = {
        "bad_json": anon.call("POST", "/api/password/login", raw=b"{" + marker.encode()),
        "bad_origin": anon.call("POST", "/api/password/login", {"username": marker, "password": marker}, same_origin=False),
        "unknown_action": anon.call("POST", "/api/password/" + marker, {"x": marker}),
    }
    leak = {}
    for key, (status, _, payload, text) in samples.items():
        body = text.decode("utf-8", "replace")
        leak[key] = {"status": status, "code": code_of(payload),
                     "echoes_input": marker in body, "has_traceback": "Traceback" in body or 'File "' in body,
                     "only_code_field": isinstance(payload, dict) and set(payload) == {"code"}}
    checks.append(check("D6_error_no_leak",
                        all(not v["echoes_input"] and not v["has_traceback"] and v["only_code_field"] and v["status"] >= 400
                            for v in leak.values()), leak))

    for client in (a, b):
        client.call("POST", "/api/password/logout", {})

    result = {"base": base, "started_kst": started, "finished_kst": datetime.now(KST).isoformat(timespec="seconds"),
              "passed": sum(c["passed"] for c in checks), "total": len(checks), "checks": checks, "notes": notes,
              "vercel_id": headers.get("x-vercel-id"), "model_calls": 0}
    out = ROOT / "evals" / "results" / f"d7_deploy_{args.label}" / "deploy_check.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    for c in checks:
        print(("통과 " if c["passed"] else "실패 ") + c["id"])
    for n in notes:
        print("참고:", n)
    print(f"{result['passed']}/{result['total']} → {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
