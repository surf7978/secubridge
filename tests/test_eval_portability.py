"""평가 스크립트의 장치 선택, 코퍼스 버전 검증, 빈 BM25 결과 처리를 지킨다."""
import sys
from pathlib import Path

import pytest

EVALS = Path(__file__).resolve().parent.parent / "evals"
sys.path.insert(0, str(EVALS))

import retrievers  # noqa: E402
import run_baseline  # noqa: E402


def test_pick_device_prefers_request():
    assert retrievers.pick_device("cpu") == "cpu"


def test_pick_device_auto_returns_known_device():
    pytest.importorskip("torch")
    assert retrievers.pick_device().split(":")[0] in {"cuda", "mps", "cpu"}


def test_parse_args_reads_device_and_dataset():
    allow, device, names = run_baseline.parse_args(["dataset_v1.jsonl", "--device", "cpu", "--allow-unfrozen"])
    assert (allow, device, names) == (True, "cpu", ["dataset_v1.jsonl"])


def test_parse_args_defaults_to_auto_device():
    assert run_baseline.parse_args(["dataset_v1.jsonl"]) == (False, None, ["dataset_v1.jsonl"])


SHA = "5b9c2ea91d97" + "0" * 52


def test_corpus_version_matches_manifest_prefix():
    assert run_baseline.corpus_version_matches([{"corpus_version": SHA[:12]}] * 2, SHA)


@pytest.mark.parametrize("rows", [
    [{"corpus_version": "aaaaaaaaaaaa"}],
    [{"corpus_version": SHA[:12]}, {"corpus_version": "aaaaaaaaaaaa"}],
    [{}],
])
def test_corpus_version_mismatch_or_mixed_is_rejected(rows):
    assert not run_baseline.corpus_version_matches(rows, SHA)


def test_corpus_version_without_manifest_is_rejected():
    assert not run_baseline.corpus_version_matches([{"corpus_version": SHA[:12]}], None)


def test_bm25_without_ngram_overlap_returns_empty():
    from backend.rag.bm25 import BM25

    index = BM25([{"chunk_id": "c1", "text": "보안약점 점검"}])
    assert index.search("zzzzzz", 10) == []
