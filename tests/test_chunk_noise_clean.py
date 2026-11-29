"""청크 잡음 정리 규칙(data/clean_chunk_noise.py) 확인."""
import json

from data.clean_chunk_noise import clean_row, find_header_keys, header_key, main, noise_lines

TOC = "제1장\n개\n요\n제2장\n소\n프\n트\n웨\n어\n제3장\n분\n석․\n설\n계"


def _row(text, **kw):
    base = {"chunk_id": "doc-0001-c00001", "doc_id": "doc-0001", "source_path": "kisa/a.pdf",
            "duplicate_of": None, "page_spans": None, "chars": len(text), "chunk_sha256": "x", "text": text}
    return {**base, **kw}


def test_vertical_toc_block_is_removed_and_body_kept():
    text = f"본문 첫 줄이다.\n{TOC}\n둘째 문장이다."
    out = clean_row(_row(text))
    assert out["text"] == "본문 첫 줄이다.\n둘째 문장이다."
    assert out["chars"] == len(out["text"]) and out["chunk_sha256"] != "x"


def test_split_table_header_without_chapter_lines_is_kept():
    text = "항목\n평가\n지표\n인증\n기관\n배점\n심사\n기관\n배점\n1 보안 점검 10"
    assert noise_lines(text) == set()
    assert clean_row(_row(text)) is None


def test_isms_style_toc_with_number_lines_is_removed():
    text = "조직도\n1\n1\n관\n리\n체\n계\n수\n립\n2\n보\n호\n대\n책\n11\n본문입니다."
    assert clean_row(_row(text))["text"] == "조직도\n본문입니다."


def test_running_header_needs_listed_key():
    line = "58 소프트웨어 개발보안 가이드"
    assert header_key(line) == "# 소프트웨어 개발보안 가이드"
    assert header_key("거버넌스 1") is None  # 한글 4자는 표 행일 수 있어 후보에서 뺀다
    text = f"앞 문장이다.\n{line}\n뒷 문장이다."
    assert clean_row(_row(text)) is None
    assert clean_row(_row(text), ["# 소프트웨어 개발보안 가이드"])["text"] == "앞 문장이다.\n뒷 문장이다."


def test_header_keys_need_five_repeats_in_pdf():
    rows = [_row(f"본문\n{n} 소프트웨어 개발보안 가이드") for n in range(5)]
    assert find_header_keys(rows) == {"doc-0001": ["# 소프트웨어 개발보안 가이드"]}
    assert find_header_keys(rows[:4]) == {}
    assert find_header_keys([dict(r, source_path="a.md") for r in rows]) == {}


def test_page_spans_follow_removed_lines():
    text = "가나다\n" + TOC + "\n라마바"
    spans = [{"page": 3, "start": 0, "end": 3}, {"page": 4, "start": 4, "end": len(text) - 1}]
    out = clean_row(_row(text, page_spans=spans))
    assert out["text"] == "가나다\n라마바"
    assert out["page_spans"] == [{"page": 3, "start": 0, "end": 3}, {"page": 4, "start": 4, "end": 6}]


def test_cli_limit_is_idempotent_and_skips_duplicates(tmp_path, monkeypatch):
    noisy = f"앞 문장\n{TOC}\n뒤 문장"
    rows = [_row(noisy, chunk_id=f"doc-0001-c{i:05d}") for i in range(3)]
    rows.append(_row(noisy, chunk_id="doc-0001-c00009", duplicate_of="doc-0001-c00000"))
    path, headers, changed = tmp_path / "chunks.jsonl", tmp_path / "h.json", tmp_path / "changed.json"
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    headers.write_text("{}", encoding="utf-8")
    run = lambda *extra: (monkeypatch.setattr("sys.argv", ["x", "--chunks", str(path), "--headers", str(headers),  # noqa: E731
                                                          "--changed-out", str(changed), *extra]), main())
    run("--limit", "2")
    assert json.loads(changed.read_text()) == ["doc-0001-c00000", "doc-0001-c00001"]
    run()
    assert json.loads(changed.read_text()) == ["doc-0001-c00002"]
    run()
    assert json.loads(changed.read_text()) == []
    out = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert [r["text"] for r in out[:3]] == ["앞 문장\n뒤 문장"] * 3 and out[3]["text"] == noisy
