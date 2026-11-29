"""서버 시작 준비(warmup)는 실패해도 시작을 막지 않고, 단계 결과만 남긴다."""
from backend import warmup


def test_warm_runtime_runs_every_step_and_reports_failure_class_only():
    calls = []

    def ok():
        calls.append("ok")

    def broken():
        calls.append("broken")
        raise RuntimeError("secret detail must not be reported")

    result = warmup.warm_runtime(steps=(("first", ok), ("second", broken), ("third", ok)))

    assert calls == ["ok", "broken", "ok"]
    assert result == {"first": "ok", "second": "RuntimeError", "third": "ok"}


def test_default_steps_cover_cold_start_costs_seen_in_tag_probe():
    assert [name for name, _ in warmup.STEPS] == [
        "chat_model_module", "search_index", "dense_vectors", "workflow_bridge",
    ]
