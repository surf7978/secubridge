from pathlib import Path
from types import SimpleNamespace

import pytest

from evals import compare_chunk_noise


@pytest.mark.parametrize(("status", "expected"), [("", False), (" M data/CHUNKING.md\n", True)])
def test_git_is_dirty_reads_actual_porcelain_status(monkeypatch, status, expected):
    calls = []

    def run(args, **kwargs):
        calls.append((args, kwargs))
        return SimpleNamespace(stdout=status)

    monkeypatch.setattr(compare_chunk_noise.subprocess, "run", run)

    assert compare_chunk_noise.git_is_dirty() is expected
    assert calls[0][0] == ["git", "status", "--porcelain"]
    assert calls[0][1]["cwd"] == compare_chunk_noise.ROOT


def test_default_output_is_unique_and_separate_from_recorded_evidence():
    first = compare_chunk_noise.resolve_output_path(None)
    second = compare_chunk_noise.resolve_output_path(None)

    assert first.parent == compare_chunk_noise.ROOT / "evals/results/rag_chunk_noise_compare_runs"
    assert first != second


def test_existing_output_requires_explicit_overwrite(tmp_path: Path):
    output = tmp_path / "result.jsonl"
    output.write_text("existing evidence\n", encoding="utf-8")

    with pytest.raises(FileExistsError, match="--overwrite"):
        compare_chunk_noise.open_output(output)
    assert output.read_text(encoding="utf-8") == "existing evidence\n"

    with compare_chunk_noise.open_output(output, overwrite=True) as handle:
        handle.write("replacement\n")
    assert output.read_text(encoding="utf-8") == "replacement\n"
