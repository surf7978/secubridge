"""키 없는 데모 모드의 대표 질문 3건 기록(data/demo_recordings.jsonl)을 다시 만든다.

    python scripts/record_demo.py            # 미리보기(호출 없음)
    python scripts/record_demo.py --execute  # 실제 호출 후 기록 파일을 덮어씀

데모 모드 그래프를 그대로 실행하고(검색은 데모와 같은 BM25), 재생 자리에서만 실제 모델을 호출한다.
그래서 기록 키(단계·질문·검색 해시·입력)가 데모 재생 때와 같다. 키 값과 프롬프트·응답 원문은 출력하지 않는다.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
OUTPUT = ROOT / "data" / "demo_recordings.jsonl"
MODEL = "openai/gpt-4o-mini"
ATTEMPTS = 3
CASES = (  # tests/test_demo_api.py와 같은 질문
    ("map_standard", "Java 외부 입력값으로 동적 SQL 질의를 만들 때의 SQL 삽입 보안약점과 안전한 조치 기준은?", None),
    ("fix_plan", "Java에서 외부 입력값을 동적으로 SQL 질의문에 넣는 SQL 삽입 취약점에 대한 수정 방법은?",
     'String id = request.getParameter("id");\n'
     'String sql = "SELECT * FROM users WHERE id = \'" + id + "\'";\n'
     'Statement statement = connection.createStatement();\n'
     'ResultSet rows = statement.executeQuery(sql);'),
    ("recheck_items", "Java SQL 쿼리에 외부 입력값을 넣을 때 SQL 삽입 방지와 입력값 검증 적용 여부를 점검할 항목은?", None),
)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--execute", action="store_true")
    ap.add_argument("--max-cost-usd", type=float, default=0.20)
    ap.add_argument("--env-dir", type=Path, default=ROOT, help="키 파일(.env)이 있는 폴더")
    args = ap.parse_args()
    if not args.execute:
        print(f"미리보기: 질문 {len(CASES)}건, 모델 {MODEL}, 비용 상한 ${args.max_cost_usd:.2f}. --execute로 실행합니다.")
        return 0
    from dotenv import dotenv_values
    # 키만 가져온다. DB 주소 등 다른 값은 데모 실행과 다르게 만들 수 있어 읽지 않는다.
    key = dotenv_values(args.env_dir / ".env").get("OPENROUTER_API_KEY")
    if key and not os.getenv("OPENROUTER_API_KEY"):
        os.environ["OPENROUTER_API_KEY"] = key
    if not os.getenv("OPENROUTER_API_KEY", "").strip():
        raise SystemExit("OPENROUTER_API_KEY가 없어 중단했습니다.")
    secret = "record-demo-local-only-" + os.urandom(24).hex()
    os.environ.update(DEMO_MODE="1", MULTI_AGENT_ENABLED="0", DEEP_AGENT_ENABLED="0", LANGFUSE_ENABLED="0", OPENROUTER_CHAT_MODEL=MODEL, AUTH_SECRET=secret)

    import jwt
    from fastapi.testclient import TestClient
    from backend import main as app_main
    from backend.graph import llm_adapters as la
    from backend.services import llm
    from backend.services.llm import LLMRunUsage, make_demo_recording

    entries, usage = [], LLMRunUsage(max_attempts=la.MAX_WORKFLOW_LLM_ATTEMPTS * len(CASES) * ATTEMPTS)
    live = la._invoke_structured

    def record(schema, *, prompt_name, payload, replay_context, replay_payload=None, runtime, **kw):
        spent = sum(r.get("cost_usd") or 0 for r in usage.snapshot()["requests"])
        if spent >= args.max_cost_usd:
            raise RuntimeError("DEMO_RECORD_COST_LIMIT")
        ctx = dict(getattr(runtime, "context", None) or {}, workflow_run_usage=usage)
        la.DEMO_MODE = llm.DEMO_MODE = False  # 모델 호출 동안만 끈다. 검색(BM25)은 데모 그대로다.
        try:
            result = live(schema, prompt_name=prompt_name, payload=payload, replay_context=replay_context,
                          replay_payload=replay_payload, runtime=SimpleNamespace(context=ctx), **kw)
        finally:
            la.DEMO_MODE = llm.DEMO_MODE = True
        if prompt_name in la.DEMO_REPLAY_STAGES:
            entries.append(make_demo_recording(
                prompt_name, dict(replay_context), dict(replay_payload if replay_payload is not None else payload),
                result.model_dump(mode="json"), source_model=MODEL))
        return result

    la._invoke_structured = record
    token = jwt.encode({"sub": "demo-recorder", "project_ids": ["g2-public-demo"],
                        "exp": datetime.now(timezone.utc) + timedelta(minutes=30)}, secret, algorithm="HS256")
    kept = []
    with TestClient(app_main.app) as client:
        for task, question, code in CASES:
            for attempt in range(1, ATTEMPTS + 1):  # 답변은 회차마다 달라 검증 탈락이 있다. 탈락한 회차의 기록은 버린다.
                entries.clear()
                res = client.post("/v1/remediation/answer", headers={"Authorization": f"Bearer {token}"},
                                  json={"project_id": "g2-public-demo", "task": task, "finding_text": question, "code_snippet": code})
                body = res.json()
                ok = res.status_code == 200 and body.get("status") != "no_result" and bool(body.get("claims"))
                print(f"{task} {attempt}회: HTTP {res.status_code} status={body.get('status')} "
                      f"claims={len(body.get('claims') or [])}", flush=True)
                if ok:
                    kept.extend(entries)
                    break
            else:
                raise SystemExit("답변이 없어 기록을 쓰지 않고 중단했습니다.")
    entries[:] = kept
    keys = [e["request_sha256"] for e in entries]
    if not entries or len(set(keys)) != len(keys):
        raise SystemExit("기록이 비었거나 키가 겹쳐 중단했습니다.")
    OUTPUT.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in entries), encoding="utf-8")
    cost = sum(r.get("cost_usd") or 0 for r in usage.snapshot()["requests"])
    print(f"기록 {len(entries)}건, 호출 {usage.snapshot()['attempts']}회, 공급자 보고 비용 ${cost:.4f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
