import json

import pytest

from evals.run_single_agent_baseline import _record_evidence_steps
from evals.single_agent_baseline_contracts import (
    EVALS,
    ROOT,
    _load_task_map,
    case_result,
    graph_input,
    validate_inputs,
)


def test_frozen_v1_task_map_is_complete_and_matches_corpus():
    identity = validate_inputs(
        EVALS / "dataset_v1.jsonl",
        EVALS / "single_agent_baseline_tasks_v1.jsonl",
        EVALS / "FROZEN.json",
        ROOT / "data" / "manifest.jsonl",
        require_v2=False,
    )

    assert identity["frozen"] is True
    assert identity["dataset_version"] == "v1"
    assert len(identity["rows"]) == 30
    assert len(identity["task_map"]) == 30


def test_official_run_requires_v2_even_when_v1_is_frozen():
    with pytest.raises(ValueError, match="OFFICIAL_SINGLE_AGENT_BASELINE_REQUIRES_V2"):
        validate_inputs(
            EVALS / "dataset_v1.jsonl",
            EVALS / "single_agent_baseline_tasks_v1.jsonl",
            EVALS / "FROZEN.json",
            ROOT / "data" / "manifest.jsonl",
            require_v2=True,
        )


def test_task_map_rejects_duplicate_ids_and_noncanonical_tasks(tmp_path):
    duplicates = tmp_path / "duplicates.jsonl"
    duplicates.write_text(
        '{"id":1,"task":"fix_plan","rationale":"a"}\n'
        '{"id":1,"task":"map_standard","rationale":"b"}\n',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="TASK_MAP_ID_DUPLICATE"):
        _load_task_map(duplicates, {1})

    invalid = tmp_path / "invalid.jsonl"
    invalid.write_text(
        '{"id":1,"task":"recheck_items","rationale":"not in this task scope"}\n',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="TASK_MAP_TASK_INVALID_1"):
        _load_task_map(invalid, {1})


def test_graph_input_does_not_include_gold_or_task_rationale():
    row = {
        "id": 1,
        "input": "SQL 삽입을 어떻게 막나요?",
        "expected": "Expected answer",
        "gold_chunks": ["doc-1-c1"],
    }

    prepared = graph_input(row, "fix_plan")

    assert prepared["question"] == row["input"]
    assert prepared["task"] == "fix_plan"
    assert "expected" not in prepared
    assert "gold_chunks" not in prepared
    assert "rationale" not in prepared


def test_case_result_marks_human_review_pending():
    result = case_result(
        1,
        "fix_plan",
        {"status": "drafted", "orchestration_mode": "single_agent", "draft": {}},
        {"attempts": 1},
        "trace-1",
    )

    assert result["score_status"] == "pending_human_review"
    assert result["execution_status"] == "completed"
    assert result["case_id"] == "Q001"


def test_evidence_steps_distinguish_search_hits_and_accepted_evidence():
    steps = []
    hits = iter([
        [{"chunk_id": "a"}, {"chunk_id": "b"}],
        [{"chunk_id": "b"}, {"chunk_id": "c"}],
        [],
        [{"chunk_id": "d"}],
    ])
    reviews = iter([
        {"sufficient": False, "chunk_reviews": [{"chunk_id": "a", "support": "partial"}]},
        {"sufficient": True, "chunk_reviews": [
            {"chunk_id": "c", "support": "direct"}, {"chunk_id": "b", "support": "partial"},
        ]},
    ])
    retrieve, grade = _record_evidence_steps(
        lambda query, *, k: next(hits), lambda **kwargs: next(reviews), steps,
    )

    retrieve("first query", k=5)
    grade()
    retrieve("rewritten query", k=5)
    grade()
    retrieve("no hits", k=5)
    retrieve("grader did not finish", k=5)

    assert steps == [
        {"retrieved_chunk_ids": ["a", "b"], "accepted_chunk_ids": [],
         "evidence_sufficient": False},
        {"retrieved_chunk_ids": ["b", "c"], "accepted_chunk_ids": ["b", "c"],
         "evidence_sufficient": True},
        {"retrieved_chunk_ids": [], "accepted_chunk_ids": None, "evidence_sufficient": False},
        {"retrieved_chunk_ids": ["d"], "accepted_chunk_ids": None, "evidence_sufficient": None},
    ]
