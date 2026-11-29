"""Recorded response key and manifest checks."""
from __future__ import annotations

import json
import pytest
from backend.services import llm


def test_demo_recording_key_is_canonical_and_binds_full_payload():
    context = {
        "task": "map_standard",
        "question": "SQL 삽입 조치",
        "code_snippet": None,
        "retrieval_hash": "a" * 64,
    }
    payload = {"question": context["question"], "candidate_chunks": ["public"]}

    key = llm.demo_recording_key("map_standard", context, payload)
    reordered = llm.demo_recording_key(
        "map_standard", dict(reversed(list(context.items()))),
        dict(reversed(list(payload.items()))),
    )

    assert key == reordered
    assert key != llm.demo_recording_key(
        "map_standard", context, {**payload, "candidate_chunks": ["changed"]},
    )
    assert len(key) == 64


def test_demo_recording_replays_only_with_matching_manifest(tmp_path, monkeypatch, caplog):
    path = tmp_path / "demo_recordings.jsonl"
    context = {
        "task": "map_standard", "question": "SQL 삽입 조치",
        "code_snippet": None, "retrieval_hash": "a" * 64,
    }
    payload = {"candidate_chunks": ["public"]}
    output = {"claims": [{"text": "supported", "citation_ids": ["chunk-1"]}]}
    manifest = ["b" * 64]
    monkeypatch.setattr(llm, "DEMO_RECORDINGS_PATH", path)
    monkeypatch.setattr(llm, "_manifest_sha256", lambda: manifest[0])
    entry = llm.make_demo_recording(
        "map_standard", context, payload, output, source_model="public-test-model",
    )
    path.write_text(json.dumps(entry) + "\n", encoding="utf-8")
    llm.clear_demo_recording_cache()

    assert llm.demo_recordings_status() == "ready"
    assert llm.replay_demo_output("map_standard", context, payload) == output

    manifest[0] = "c" * 64
    assert llm.demo_recordings_status() == "stale"
    assert llm.replay_demo_output("map_standard", context, payload) is None
    assert "DEMO_RECORDING_CORPUS_MISMATCH" in caplog.text


def test_malformed_demo_recordings_fail_closed(tmp_path, monkeypatch):
    path = tmp_path / "demo_recordings.jsonl"
    path.write_text(json.dumps({"request_sha256": "0" * 64, "stage": [], "output": {}}) + "\n", encoding="utf-8")
    monkeypatch.setattr(llm, "DEMO_RECORDINGS_PATH", path)
    llm.clear_demo_recording_cache()

    assert llm.demo_recordings_status() == "invalid"
