from evals import run_baseline


def test_retrieval_metrics_are_linked_to_each_query_trace(monkeypatch):
    calls = []

    def capture(**values):
        calls.append(values)
        return True

    monkeypatch.setattr(run_baseline, "create_evaluation_score", capture)
    metrics = {
        method: {
            "recall@5": 0.25,
            "recall@10": 0.5,
            "mrr": 0.4,
            "ndcg@10": 0.45,
        }
        for method in ("bm25", "dense", "rrf")
    }

    count = run_baseline.record_query_scores(
        trace_id="trace-1",
        run_id="run-1",
        query_id="Q001",
        dataset_sha256="a" * 64,
        metrics=metrics,
    )

    assert count == 12
    assert len(calls) == 12
    assert {call["trace_id"] for call in calls} == {"trace-1"}
    assert {call["query_id"] for call in calls} == {"Q001"}
    assert {call["run_id"] for call in calls} == {"run-1"}
    assert {call["name"] for call in calls} == {
        f"{method}_{metric}"
        for method in ("bm25", "dense", "rrf")
        for metric in ("recall_at_5", "recall_at_10", "mrr", "ndcg_at_10")
    }


def test_retrieval_metrics_are_not_uploaded_without_a_langfuse_trace(monkeypatch):
    monkeypatch.setattr(
        run_baseline,
        "create_evaluation_score",
        lambda **_values: (_ for _ in ()).throw(AssertionError("must not submit")),
    )
    assert run_baseline.record_query_scores(
        trace_id=None,
        run_id="run-1",
        query_id="Q001",
        dataset_sha256="a" * 64,
        metrics={"rrf": {"mrr": 0.5}},
    ) == 0
