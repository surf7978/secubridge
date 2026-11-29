import json
import os
from pathlib import Path
import subprocess
import sys
from hashlib import sha256


ROOT = Path(__file__).resolve().parents[1]


def test_cli_defaults_to_zero_provider_attempt_demo(tmp_path):
    text = "PreparedStatement에 바인딩 변수를 사용한다."
    case = {
        "case_id": "cli-smoke-1",
        "task": "fix_plan",
        "question": "SQL 삽입을 어떻게 수정하나요?",
        "code_snippet": "query = \"SELECT * FROM users WHERE id='\" + id;",
        "evidence_sufficient": True,
        "corpus_version": "cli-smoke-v1",
        "retrieval_hits": [{
            "chunk": {
                "chunk_id": "doc-1-c00001",
                "doc_id": "doc-1",
                "source_sha256": "a" * 64,
                "text": text,
                "start": 0,
                "end": len(text),
                "text_sha256": sha256(text.encode()).hexdigest(),
                "page_index": 1,
                "document_version": "v1",
            },
            "rank": 1,
            "score": 0.9,
            "retrieval_method": "rrf",
        }],
    }
    cases_path = tmp_path / "cases.jsonl"
    output_path = tmp_path / "result.jsonl"
    cases_path.write_text(json.dumps(case, ensure_ascii=False) + "\n", encoding="utf-8")
    env = os.environ.copy()
    env.update({"DEMO_MODE": "0", "LANGFUSE_ENABLED": "0"})

    result = subprocess.run(
        [sys.executable, str(ROOT / "evals" / "run_deep_agent_toggle.py"),
         str(cases_path), "--output", str(output_path)],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    rows = [json.loads(line) for line in output_path.read_text(encoding="utf-8").splitlines()]
    assert rows[0]["scope"] == "paired_fix_plan"
    assert rows[0]["official_evaluation"] is False
    assert rows[1]["arms"]["off"]["comparison_status"] == "demo"
    assert rows[1]["arms"]["on"]["comparison_status"] == "demo"
    assert rows[1]["batch_usage"]["attempts"] == 0
