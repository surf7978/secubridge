"""대체재 비교(EVAL_REPORT 10장): 같은 질문 5개를 범용 챗봇과 우리 서비스에 넣고 원문을 저장한다.

- 범용 챗봇: 검색 없이 질문(+코드)만 넣는다. 시스템 프롬프트 없음. 모델은 --chatbot-models.
- 우리 서비스: `/v1/remediation/answer`와 같은 그래프(build_graph + create_workflow_adapters)를
  MemorySaver로 로컬 실행한다. 승인 대기(interrupt)에서 멈춘 초안을 그대로 기록한다.
- 모든 모델 호출은 backend.services.llm을 거친다. 판정은 사람이 `JUDGMENT.md`에 적는다.

실행: PROJ3_ENV=<.env 경로> python -m evals.run_substitute_compare --live --out-dir evals/results/substitute_compare_20261112
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import time
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
QUESTIONS = Path(__file__).resolve().parent / "substitute_questions.jsonl"


def _args(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="실제 모델 호출. 없으면 질문 파일만 점검")
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--chatbot-models", default="openai/gpt-4o-mini")
    parser.add_argument("--orchestration-mode", default="g4_multi_agent",
                        choices=["single_agent", "g4_multi_agent"])
    parser.add_argument("--only", choices=["chatbot", "service", "both"], default="both")
    return parser.parse_args(argv)


def _questions():
    rows = [json.loads(line) for line in QUESTIONS.read_text(encoding="utf-8").splitlines() if line.strip()]
    if len(rows) != 5 or len({row["id"] for row in rows}) != 5:
        raise ValueError("QUESTIONS_MUST_BE_5_UNIQUE")
    for row in rows:
        if row["task"] not in {"map_standard", "fix_plan", "recheck_items"}:
            raise ValueError(f"TASK_INVALID:{row['id']}")
    return rows


def _chatbot_prompt(row) -> str:
    text = row["question"]
    if row.get("code_snippet"):
        text += "\n\n```java\n" + row["code_snippet"] + "\n```"
    return text


def _run_chatbot(rows, model: str):
    from backend.services import llm

    out = []
    for row in rows:
        started = time.perf_counter()
        try:
            result = llm.complete(
                [{"role": "user", "content": _chatbot_prompt(row)}],
                model=model, max_tokens=1800, temperature=0.0, timeout=120.0,
                phase="substitute_compare_chatbot",
            )
            out.append({"id": row["id"], "model": model, "answer": result.get("text"),
                        "cost_usd": result.get("cost_usd"), "error": None,
                        "latency_s": round(time.perf_counter() - started, 2)})
        except Exception as exc:  # 실패도 그대로 기록한다
            out.append({"id": row["id"], "model": model, "answer": None, "cost_usd": None,
                        "error": type(exc).__name__ + ":" + str(exc)[:200],
                        "latency_s": round(time.perf_counter() - started, 2)})
        print(f"chatbot {model} {row['id']} {'ok' if out[-1]['error'] is None else out[-1]['error']}", flush=True)
    return out


def _run_service(rows, mode: str):
    from langgraph.checkpoint.memory import MemorySaver

    from backend import main as service
    from backend.contracts import Scope
    from backend.graph.build import build_graph
    from backend.graph.checkpointing import project_checkpoint_config
    from backend.graph.llm_adapters import create_workflow_adapters

    graph = build_graph(checkpointer=MemorySaver(), approval_recorder=lambda *_a: None,
                        **create_workflow_adapters())
    scope = Scope(user_id="substitute-compare", project_id="substitute-compare")
    out = []
    for row in rows:
        execution_id = uuid4().hex
        context = service._runtime_context(orchestration_mode=mode)
        started = time.perf_counter()
        try:
            state = graph.invoke(
                {"task": row["task"], "question": row["question"],
                 "code_snippet": row.get("code_snippet"), "scope": scope.model_dump()},
                config=project_checkpoint_config(scope, execution_id), context=context,
            )
            usage = context["workflow_run_usage"].snapshot()
            response = service._response(state, execution_id=execution_id, mode="live",
                                         llm_attempts=usage["attempts"],
                                         interrupted=bool(state.get("__interrupt__")))
            out.append({"id": row["id"], "mode": mode, "response": response.model_dump(mode="json"),
                        "usage": {k: usage.get(k) for k in ("attempts", "total_tokens", "cost_usd", "cost_source")},
                        "error": None, "latency_s": round(time.perf_counter() - started, 2)})
        except Exception as exc:
            out.append({"id": row["id"], "mode": mode, "response": None, "usage": None,
                        "error": type(exc).__name__ + ":" + str(exc)[:200],
                        "latency_s": round(time.perf_counter() - started, 2)})
        print(f"service {row['id']} {out[-1]['error'] or out[-1]['response']['status']}", flush=True)
    return out


def main(argv=None) -> int:
    args = _args(sys.argv[1:] if argv is None else argv)
    rows = _questions()
    if not args.live:
        print(f"점검 통과: 질문 {len(rows)}건. 모델 호출 없음.")
        return 0
    os.environ["DEMO_MODE"] = "0"
    os.environ.setdefault("DENSE_VECTOR_DIR", str(ROOT / "data" / "emb_api"))
    from dotenv import load_dotenv

    load_dotenv(os.environ.get("PROJ3_ENV", ROOT / ".env"), override=False)
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    args.out_dir.mkdir(parents=True, exist_ok=True)
    if args.only in {"chatbot", "both"}:
        for model in [m.strip() for m in args.chatbot_models.split(",") if m.strip()]:
            path = args.out_dir / f"chatbot_{model.replace('/', '__')}.json"
            path.write_text(json.dumps(_run_chatbot(rows, model), ensure_ascii=False, indent=1), encoding="utf-8")
    if args.only in {"service", "both"}:
        path = args.out_dir / f"service_{args.orchestration_mode}.json"
        path.write_text(json.dumps(_run_service(rows, args.orchestration_mode), ensure_ascii=False, indent=1),
                        encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
