"""Run paired Deep Agent fix-plan cases against a fixed retrieval snapshot.

Free demo mode is the default. Use --live only for an explicitly bounded local
pilot; this runner records drafts but does not score them or replace preregistration.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
from uuid import uuid4

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from backend.services.artifact_identity import sha256_utf8_lf

DEFAULT_OUTPUT_DIR = ROOT / "evals" / "results"
PROTECTED_OUTPUTS = {"dataset_v1.jsonl", "dataset_v2.jsonl", "FROZEN.json"}


def _read_cases(path: Path, maximum: int) -> tuple[list[dict], str]:
    if path.name in PROTECTED_OUTPUTS:
        raise ValueError("FROZEN_EVALUATION_SET_IS_NOT_A_DEEP_AGENT_CASE_FILE")
    raw = path.read_bytes()
    cases = []
    for line_number, line in enumerate(raw.decode("utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            case = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"INVALID_JSONL_LINE_{line_number}") from exc
        if not isinstance(case, dict):
            raise ValueError(f"EVAL_CASE_OBJECT_REQUIRED_LINE_{line_number}")
        cases.append(case)
        if len(cases) > maximum:
            raise ValueError("MAX_CASES_EXCEEDED")
    if not cases:
        raise ValueError("EVAL_CASES_REQUIRED")
    return cases, sha256_utf8_lf(path)


def _args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cases", type=Path, help="JSONL with case_id, question, code_snippet and fixed retrieval_hits")
    parser.add_argument("--output", type=Path, help="Local JSONL output path (default: timestamped evals/results file)")
    parser.add_argument("--max-cases", type=int, help="Required with --live; hard limit on cases in this run")
    parser.add_argument("--max-provider-attempts", type=int, help="Required with --live; hard batch-wide limit across Deep Agent, writer and verifier requests")
    parser.add_argument("--env-file", type=Path, help="Local .env path for --live (defaults to this checkout's .env)")
    parser.add_argument("--live", action="store_true", help="Use the OpenRouter-backed Deep Agent, answer writer and verifier; Deep Agent allows at most three attempts per eligible case")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _args(sys.argv[1:] if argv is None else argv)
    cases_path = args.cases.resolve()
    if not cases_path.is_file():
        print("사례 JSONL 파일을 찾을 수 없습니다.", file=sys.stderr)
        return 2

    if args.live:
        if type(args.max_cases) is not int or args.max_cases < 1:
            print("실제 모델 호출에는 --max-cases를 1 이상으로 지정해야 합니다.", file=sys.stderr)
            return 2
        if type(args.max_provider_attempts) is not int or args.max_provider_attempts < 1:
            print("실제 모델 호출에는 --max-provider-attempts를 1 이상으로 지정해야 합니다.", file=sys.stderr)
            return 2
        load_dotenv(args.env_file or ROOT / ".env", override=False)
        if not os.getenv("OPENROUTER_CHAT_MODEL", "").strip() or not os.getenv("OPENROUTER_API_KEY", "").strip():
            print("실제 실행에는 저장소 .env의 OPENROUTER_CHAT_MODEL과 OPENROUTER_API_KEY가 필요합니다.", file=sys.stderr)
            return 2
        os.environ["DEMO_MODE"] = "0"
        maximum = args.max_cases
        max_attempts = args.max_provider_attempts
        mode = "live_paired_fix_plan_pilot"
    else:
        # Keep a locally configured DEMO_MODE=0 from causing a provider call by accident.
        os.environ["DEMO_MODE"] = "1"
        maximum = args.max_cases or 50
        max_attempts = args.max_provider_attempts or 3
        mode = "demo_paired_fix_plan_smoke"

    if args.max_cases is not None and args.max_cases < 1:
        print("--max-cases는 1 이상이어야 합니다.", file=sys.stderr)
        return 2
    try:
        cases, cases_sha256 = _read_cases(cases_path, maximum)
        from backend.graph.deep_agent_eval import build_deep_agent_eval_graph, run_paired_cases
        from backend.services.langfuse_service import flush_observations

        graph = build_deep_agent_eval_graph()
        run_id = uuid4().hex
        rows = list(run_paired_cases(
            graph, cases, run_id=run_id, max_total_attempts=max_attempts,
        ))
    except (ValueError, OSError, UnicodeError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except Exception as exc:
        # Do not print exception text; it can include prompt or provider data.
        print(f"평가 실행 실패: {type(exc).__name__}", file=sys.stderr)
        return 1

    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    model_id = os.getenv("OPENROUTER_CHAT_MODEL") if args.live else None
    metadata = {
        "record_type": "run_metadata",
        "run_id": run_id,
        "mode": mode,
        "scope": "paired_fix_plan",
        "started_at_utc": now,
        "cases_sha256": cases_sha256,
        "case_count": len(rows),
        "model_id": model_id,
        "deep_agent_attempt_limit_per_case": 3 if args.live else 0,
        "max_provider_attempts": max_attempts,
        "official_evaluation": False,
    }
    out = args.output.resolve() if args.output else DEFAULT_OUTPUT_DIR / f"deep_agent_toggle_{run_id[:12]}.jsonl"
    if out.name in PROTECTED_OUTPUTS:
        print("동결 평가셋 파일은 출력 대상으로 사용할 수 없습니다.", file=sys.stderr)
        return 2
    if out.exists():
        print("출력 파일이 이미 있습니다. 다른 --output 경로를 지정하세요.", file=sys.stderr)
        return 2
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(metadata, ensure_ascii=False, separators=(",", ":")) + "\n")
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
    flush_observations()
    print(f"모드: {mode} (답변 결과를 자동 채점하지 않음)")
    print(f"문항: {len(rows)} / 사례 SHA-256: {cases_sha256}")
    print(f"저장: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
