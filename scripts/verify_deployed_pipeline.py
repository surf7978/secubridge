"""배포 질문 1건 또는 기존 트레이스 재조회. 모델 요청 자동 재전송 없음."""
import argparse
import base64
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
BASE = "https://proj3-d-179014930688.asia-northeast3.run.app"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # 인증 헤더를 다른 주소에 전달하지 않는다.


def http_json(url, *, body=None, headers=None, timeout=15):
    request = urllib.request.Request(url, headers={"Content-Type": "application/json", **(headers or {})},
        data=None if body is None else json.dumps(body, ensure_ascii=False).encode())
    try:
        with urllib.request.build_opener(NoRedirect()).open(request, timeout=timeout) as response:
            return response.status, dict(response.headers), json.load(response)
    except urllib.error.HTTPError as error:
        return error.code, {}, {}  # 오류 본문에 포함될 수 있는 비밀값은 저장하지 않는다.


def verify_langfuse(values, record, *, fetch=http_json, sleep=time.sleep):
    result = {"verified": False, "received": False, "state": "lookup_error", "attempts": []}
    trace_id = record.get("trace_id") or ""
    base = (values.get("LANGFUSE_BASE_URL") or "").rstrip("/")
    url = urllib.parse.urlsplit(base)
    if (not re.fullmatch(r"[0-9a-f]{32}", trace_id) or url.scheme != "https" or not url.hostname
            or url.username or url.password or url.query or url.fragment
            or not all(values.get(k) for k in ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY"))):
        return {**result, "error_type": "INVALID_LOOKUP_CONFIG"}
    start = datetime.fromisoformat(record["started_at_utc"].replace("Z", "+00:00"))
    if start.utcoffset() is None:
        return {**result, "error_type": "TIMEZONE_REQUIRED"}
    query = {"traceId": trace_id, "fromStartTime": (start - timedelta(minutes=5)).isoformat(),
        "toStartTime": (start + timedelta(minutes=15)).isoformat(), "limit": 100,
        "fields": "core,basic,model,usage"}
    expected = max(1, record.get("response", {}).get("llm_attempts") or 1)
    auth = base64.b64encode((values["LANGFUSE_PUBLIC_KEY"] + ":" + values["LANGFUSE_SECRET_KEY"]).encode()).decode()
    result.update(lookup_method="observations_v2", expected_generations=expected)
    for attempt in range(3):
        if attempt:
            sleep(2 * attempt)
        rows, params, complete = {}, dict(query), False
        for page in range(5):
            try:
                code, _, payload = fetch(base + "/api/public/v2/observations?" + urllib.parse.urlencode(params),
                    headers={"Authorization": "Basic " + auth})
            except Exception as error:
                result["attempts"].append({"error_type": error.__class__.__name__,
                    "reason_type": getattr(error, "reason", None).__class__.__name__})
                result.update(state="lookup_error", error_type=error.__class__.__name__)
                break
            result["attempts"].append({"http_status": code, "attempt": attempt + 1, "page": page + 1})
            if code != 200:
                result.update(state="lookup_error", error_type={401: "AUTHENTICATION", 403: "PERMISSION",
                    404: "API_NOT_AVAILABLE", 429: "RATE_LIMIT"}.get(code, "HTTP_ERROR"))
                if code < 500:
                    return result
                break
            data = payload.get("data") if isinstance(payload, dict) else None
            if not isinstance(data, list) or any(not isinstance(o, dict) or o.get("traceId") != trace_id or not o.get("id") for o in data):
                return {**result, "error_type": "INVALID_OBSERVATIONS_RESPONSE"}
            rows.update({o["id"]: o for o in data})
            cursor = (payload.get("meta") or {}).get("cursor")
            if not cursor:
                complete = True
                break
            params["cursor"] = cursor
        observations = list(rows.values())
        generations = [o for o in observations if o.get("type") == "GENERATION"]
        root_seen = any(o.get("isRootObservation") is True for o in observations)
        result.update(received=bool(observations), observation_count=len(observations),
            generation_count=len(generations), root_seen=root_seen, pagination_complete=complete,
            generations=[{k: o.get(k) for k in ("id", "name", "model", "usageDetails", "costDetails", "level")} for o in generations],
            error_observations=[o["id"] for o in observations if o.get("level") == "ERROR"])
        tokens = [(o.get("usageDetails") or {}).get("total") for o in generations]
        costs = [(o.get("costDetails") or {}).get("total") for o in generations]
        result["total_tokens"] = sum(tokens) if tokens and all(type(v) in (int, float) for v in tokens) else None
        result["total_cost_usd"] = round(sum(costs), 12) if costs and all(type(v) in (int, float) for v in costs) else None
        if complete:
            result.pop("error_type", None)
            result["state"] = "awaiting_data"
            if root_seen and len(generations) == expected and all(o.get("endTime") for o in generations):
                result.update(verified=True, state="verified", evidence_method="observations_v2_api")
                return result
        elif rows:
            result.update(state="lookup_error", error_type="PAGINATION_INCOMPLETE")
    return result


def finish_verification(record, values):
    record["langfuse"] = verify_langfuse(values, record)
    record["pipeline_verified"] = (record.get("http_status") == 200
        and record.get("db", {}).get("verified") is True and record["langfuse"]["verified"])
    record["verification_state"] = "verified" if record["pipeline_verified"] else "unverified"
    if record["pipeline_verified"]:
        record.pop("failure_stage", None)
    elif record.get("http_status") != 200:
        record["failure_stage"] = "question_request"
    elif not record.get("db", {}).get("verified"):
        record["failure_stage"] = "db_verification"
    else:
        record["failure_stage"] = "langfuse_verification"
        record["verification_state"] = record["langfuse"]["state"]


def run(record, values, execute, base_url):
    record["phase"] = "route_preflight"
    code, _, schema = http_json(base_url + "/openapi.json")
    if code != 200 or "post" not in schema.get("paths", {}).get("/v1/remediation/answer", {}):
        raise RuntimeError("DEPLOYED_QUESTION_ROUTE_MISSING")
    record["phase"] = "readiness_preflight"
    code, _, status = http_json(base_url + "/scaffold/status")
    record["readiness"] = status
    ready = {"auth": "configured", "retriever": "wired", "model": "configured",
        "db_checkpointer": "connected", "approval_store": "connected", "langfuse": "configured", "deep_agent": "disabled"}
    if code != 200 or status.get("stage") != "WORKFLOW_CONFIGURED" or any(status.get("adapters", {}).get(k) != v for k, v in ready.items()):
        raise RuntimeError("DEPLOYED_PIPELINE_NOT_READY")
    if not execute:
        record["phase"] = "ready_without_model_request"
        return
    import sys
    import jwt
    import psycopg
    sys.path.insert(0, str(ROOT))
    from backend.contracts import Scope
    from backend.graph.checkpointing import project_checkpoint_config
    case = next(json.loads(line) for line in (ROOT / "evals/dataset_v1.jsonl").read_text(encoding="utf-8-sig").splitlines()
        if line.strip() and json.loads(line)["id"] == 1)
    user, project = "local-pipeline-check", "connection-check"
    token = jwt.encode({"sub": user, "project_ids": [project], "roles": [], "exp": int(time.time()) + 600}, values["AUTH_SECRET"], algorithm="HS256")
    record.update(case_id=case["id"], question=case["input"], phase="question_request", question_requests=1)
    started = time.monotonic()
    code, headers, response = http_json(base_url + "/v1/remediation/answer", timeout=330,
        body={"project_id": project, "task": "fix_plan", "finding_text": case["input"]}, headers={"Authorization": "Bearer " + token})
    headers = {key.lower(): value for key, value in headers.items()}
    execution_id = response.get("execution_id") or headers.get("x-execution-id")
    record.update(http_status=code, response=response, elapsed_seconds=round(time.monotonic() - started, 3),
        execution_id=execution_id, trace_id=headers.get("x-trace-id"))
    if execution_id:
        record["phase"] = "db_verification"
        thread = project_checkpoint_config(Scope(user_id=user, project_id=project), execution_id)["configurable"]["thread_id"]
        try:
            with psycopg.connect(values["DATABASE_URL"], connect_timeout=10, sslmode="require", autocommit=True) as conn:
                count = conn.execute("SELECT count(*) FROM checkpoints WHERE thread_id=%s", (thread,)).fetchone()[0]
            record["db"] = {"thread_id": thread, "checkpoint_rows": count, "verified": count > 0}
        except Exception as error:
            record["db"] = {"verified": False, "error_type": error.__class__.__name__}
    record["phase"] = "langfuse_verification"
    finish_verification(record, values)
    record["phase"] = "completed"


def recheck(history, trace_id, values):
    records = [json.loads(line) for line in history.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
    original = next(r for r in reversed(records) if r.get("trace_id") == trace_id)
    record = {**original, "event_type": "verification_update", "question_requests": 0,
        "original_question_requests": original.get("original_question_requests", original.get("question_requests")),
        "verified_at_utc": datetime.now(timezone.utc).isoformat(), "db_evidence": "reused_from_original_run"}
    finish_verification(record, values)
    return record


def append_record(history, record):
    history.parent.mkdir(parents=True, exist_ok=True)
    with history.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(record, ensure_ascii=False) + "\n")


def main():
    from dotenv import dotenv_values
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--execute", action="store_true", help="배포 질문 1건 전송: 내부 모델 비용 발생 가능")
    modes.add_argument("--recheck-trace", help="원장의 기존 트레이스만 재조회: 모델 재호출 없음")
    parser.add_argument("--history", type=Path, default=ROOT / "output/run_history.jsonl")
    parser.add_argument("--base-url", default=BASE)
    args = parser.parse_args()
    values = dotenv_values(ROOT / ".env")
    if args.recheck_trace:
        try:
            record = recheck(args.history, args.recheck_trace, values)
        except (OSError, ValueError, StopIteration) as error:
            print(json.dumps({"error_type": error.__class__.__name__, "question_requests": 0}))
            return 1
    else:
        if urllib.parse.urlsplit(args.base_url).scheme != "https":
            parser.error("배포 주소는 HTTPS여야 합니다.")
        record = {"test_type": "deployed_pipeline_smoke", "attempt_id": uuid4().hex,
            "started_at_utc": datetime.now(timezone.utc).isoformat(), "endpoint": args.base_url.rstrip("/"),
            "question_requests": 0, "is_official_evaluation": False, "db": {"verified": None}, "langfuse": {"verified": None}}
        commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True)
        record["client_code_commit"] = commit.stdout.strip() if commit.returncode == 0 else None
        try:
            run(record, values, args.execute, record["endpoint"])
        except Exception as error:
            record.update(error_type=error.__class__.__name__, pipeline_verified=False)
            if isinstance(error, RuntimeError):
                record["failure_code"] = str(error)
    append_record(args.history, record)
    print(json.dumps({key: record.get(key) for key in ("phase", "failure_code", "http_status", "execution_id", "trace_id", "pipeline_verified", "verification_state", "question_requests", "langfuse")}, ensure_ascii=False))
    print("Record:", args.history)
    return 1 if record.get("pipeline_verified") is False else 0


if __name__ == "__main__":
    raise SystemExit(main())
