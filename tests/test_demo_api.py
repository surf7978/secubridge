"""FastAPI demo-mode wiring and replay response checks."""
from __future__ import annotations

import pytest


def test_demo_status_never_reports_langfuse_as_configured(monkeypatch):
    from backend import main

    monkeypatch.setattr(main, "DEMO_MODE", True)
    monkeypatch.setenv("LANGFUSE_ENABLED", "1")
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "public-test-value")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "secret-test-value")
    monkeypatch.setenv("LANGFUSE_BASE_URL", "https://langfuse.example.invalid")

    assert main.scaffold_status()["adapters"]["langfuse"] == "disabled_in_demo"


def test_real_api_replays_all_three_recorded_cases_stably_without_provider(monkeypatch):
    from datetime import datetime, timedelta, timezone
    import jwt
    from fastapi.testclient import TestClient
    from backend import main
    from backend.graph import llm_adapters

    secret = "g2-test-only-secret-" + "x" * 40
    monkeypatch.setenv("AUTH_SECRET", secret)
    monkeypatch.setenv("DEMO_MODE", "1")
    monkeypatch.setenv("LANGFUSE_ENABLED", "1")
    monkeypatch.setattr(main, "DEMO_MODE", True)
    monkeypatch.setattr(llm_adapters, "DEMO_MODE", True)
    monkeypatch.setattr(
        llm_adapters, "create_chat_model",
        lambda **_kwargs: pytest.fail("record replay attempted a provider call"),
    )
    token = jwt.encode(
        {
            "sub": "g2-recorded-test",
            "project_ids": ["g2-public-demo"],
            "exp": datetime.now(timezone.utc) + timedelta(minutes=5),
        },
        secret,
        algorithm="HS256",
    )
    cases = [
        (
            "map_standard",
            "Java 외부 입력값으로 동적 SQL 질의를 만들 때의 SQL 삽입 보안약점과 안전한 조치 기준은?",
            None,
        ),
        (
            "fix_plan",
            "Java에서 외부 입력값을 동적으로 SQL 질의문에 넣는 SQL 삽입 취약점에 대한 수정 방법은?",
            'String id = request.getParameter("id");\n'
            'String sql = "SELECT * FROM users WHERE id = \'" + id + "\'";\n'
            'Statement statement = connection.createStatement();\n'
            'ResultSet rows = statement.executeQuery(sql);',
        ),
        (
            "recheck_items",
            "Java SQL 쿼리에 외부 입력값을 넣을 때 SQL 삽입 방지와 입력값 검증 적용 여부를 점검할 항목은?",
            None,
        ),
    ]

    with TestClient(main.app) as client:
        for task, question, code_snippet in cases:
            request = {
                "project_id": "g2-public-demo",
                "task": task,
                "finding_text": question,
                "code_snippet": code_snippet,
            }
            headers = {"Authorization": f"Bearer {token}"}
            first = client.post("/v1/remediation/answer", json=request, headers=headers)
            second = client.post("/v1/remediation/answer", json=request, headers=headers)
            assert first.status_code == second.status_code == 200
            one, two = first.json(), second.json()
            assert one["status"] != "no_result"
            assert one["mode"] == "demo"
            assert one["demo_source"] == "recorded", task
            assert one["claims"] and all(claim["citations"] for claim in one["claims"])
            assert [claim["text"] for claim in one["claims"]] == [
                claim["text"] for claim in two["claims"]
            ]
            assert [
                [citation["chunk_id"] for citation in claim["citations"]]
                for claim in one["claims"]
            ] == [
                [citation["chunk_id"] for citation in claim["citations"]]
                for claim in two["claims"]
            ]
