"""Search the two public software-security guides in the portfolio."""

from functools import lru_cache
import json
from pathlib import Path
import re
from unicodedata import normalize

from backend.rag.bm25 import BM25


EXAMPLE_QUESTION = "소프트웨어 개발보안 가이드의 SQL 삽입 항목에서 바인딩 변수를 사용하는 조치 기준은 무엇인가요?"
CHUNKS = Path(__file__).resolve().parents[1] / "data/chunks.jsonl"
EVALUATION = CHUNKS.parents[1] / "evals/dataset_v2.jsonl"
GUIDES = {
    "doc-0690": "소프트웨어 개발 보안 가이드 (2021)",
    "doc-0691": "소프트웨어 보안약점 진단가이드 (2021)",
}

@lru_cache(maxsize=1)
def evaluation_questions() -> tuple[tuple[int, str], ...]:
    with EVALUATION.open(encoding="utf-8-sig") as dataset:
        return tuple((row["id"], row["input"]) for row in map(json.loads, dataset))


def _question_key(question: str) -> str:
    return " ".join(normalize("NFKC", question).casefold().split())


@lru_cache(maxsize=1)
def _live_questions() -> dict[str, str]:
    questions = (EXAMPLE_QUESTION, *(question for _, question in evaluation_questions()))
    return {_question_key(question): question for question in questions}


def live_question(question: str) -> str | None:
    return _live_questions().get(_question_key(question))


@lru_cache(maxsize=1)
def _public_index():
    chunks = []
    sources = {}
    with CHUNKS.open(encoding="utf-8-sig") as corpus:
        for line in corpus:
            row = json.loads(line)
            guide = GUIDES.get(row["doc_id"])
            start = row.get("page_start")
            if guide is None or row["duplicate_of"] is not None or not isinstance(start, int) or start < 1:
                continue
            end = row.get("page_end")
            page = f"{start}~{end}쪽" if isinstance(end, int) and end > start else f"{start}쪽"
            chunks.append({"chunk_id": row["chunk_id"], "text": row["text"]})
            sources[row["chunk_id"]] = {"chunk_id": row["chunk_id"], "title": guide,
                                        "page": page, "text": row["text"]}
    return BM25(chunks), sources


def find_sources(question: str, limit: int = 5) -> list[dict]:
    terms = re.findall(r"[a-z0-9가-힣]{2,}", question.casefold())
    if not terms:
        return []
    index, sources = _public_index()
    results = []
    for chunk_id, _ in index.search(question, k=limit * 4):
        source = sources[chunk_id]
        if any(term in source["text"].casefold() for term in terms):
            results.append(source)
        if len(results) == limit:
            break
    return results
