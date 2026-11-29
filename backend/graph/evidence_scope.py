"""채점을 통과한 청크가 질문이 지정한 시점·대상을 실제로 담는지 코드로 대조한다 (사전 등록 #27, 측정본 8051691에서 이식).

모델 판정과 달리 결정적이다. 질문의 연도와 영문 식별자가 근거에 글자 그대로 없으면 그 근거로 답하지 않는다.
표기가 다른 동의어는 잡지 못하므로 관련 문항의 과잉 거절을 평가로 확인해야 한다.
"""
import re
import unicodedata
from typing import Any, Mapping, Sequence

_YEAR = re.compile(r"(?<!\d)(?:19|20)\d{2}(?!\d)")
_IDENTIFIER = re.compile(r"(?<![A-Za-z0-9])[A-Za-z][A-Za-z0-9+#]*(?![A-Za-z0-9])|(?<!\d)\d{5,}(?!\d)")
_HANGUL = re.compile(r"[가-힣]")
# 이 서비스의 기본 문맥이라 질문에 있어도 근거 조건으로 삼지 않는 단어
_DOMAIN_WORDS = frozenset({"java", "sw", "web", "api", "url"})


def _searchable(hit: Mapping[str, Any]) -> str:
    chunk = hit["chunk"]
    parts = (chunk.get("text"), chunk.get("document_title"), chunk.get("document_version"))
    return unicodedata.normalize("NFC", " ".join(part for part in parts if part))


def filter_hits_by_scope(
    question: str, hits: Sequence[Mapping[str, Any]], *, code_snippet: str | None = None,
) -> tuple[list[Mapping[str, Any]], str | None]:
    """남길 청크와, 전부 제외됐을 때의 사유를 돌려준다."""
    years = _YEAR.findall(question)
    kept = [hit for hit in hits if all(year in _searchable(hit) for year in years)]
    if hits and not kept:
        return [], "SCOPE_YEAR_NOT_IN_EVIDENCE"
    # 영어 문장은 일반 단어까지 식별자가 되고, 코드가 있으면 변수명이 섞이므로 연도만 대조한다.
    if not _HANGUL.search(question) or (code_snippet and code_snippet.strip()):
        return kept, None
    identifiers = [
        token for token in _IDENTIFIER.findall(question)
        if len(token) >= 2 and token.lower() not in _DOMAIN_WORDS
    ]
    combined = " ".join(_searchable(hit) for hit in kept)
    for token in identifiers:
        # 두 글자 식별자는 대소문자까지 본다. 아니면 Go가 영어 단어 go에 걸린다.
        flags = 0 if len(token) == 2 else re.IGNORECASE
        if not re.search(rf"(?<![A-Za-z0-9]){re.escape(token)}(?![A-Za-z0-9])", combined, flags):
            return [], "SCOPE_IDENTIFIER_NOT_IN_EVIDENCE"
    return kept, None
