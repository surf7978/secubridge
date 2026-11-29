"""비공식 측정용 실행 중 보정 두 가지. graph_cohere_multi.py 플래그로만 켠다. 저장소 코드는 바꾸지 않는다.

1. 후보 밖 인용 처리(--writer-drop-unknown): 사전 등록 `후보밖인용_처리_사전등록_20261110.md`.
   작성기 출력(_DraftPayload)에서 후보 청크 밖을 인용한 주장만 빼고 진행한다. 남은 주장이 없으면 작성기를 한 번 더 부른다.
2. 범위 식별자 약어 대응표(--scope-alias): 사전 등록 `범위식별자_약어대응_사전등록_20261110.md`.
"""
import re
import threading

STATS = {"drafts_checked": 0, "drafts_pruned": 0, "claims_dropped": 0, "retries": 0, "retry_failed": 0}
_LOCK = threading.Lock()

ALIAS = {"DB": ["데이터베이스"], "CCTV": ["영상정보처리기기"], "ID": ["아이디", "식별자"], "PW": ["비밀번호", "패스워드"],
         "OS": ["운영체제"], "XSS": ["크로스사이트 스크립트", "크로스사이트스크립트"], "CSRF": ["크로스사이트 요청 위조"],
         "SSRF": ["서버사이드 요청 위조"], "SBOM": ["소프트웨어 자재명세서"], "OTP": ["일회용 비밀번호"], "MFA": ["다중 인증", "다중요소 인증"]}


def _bump(**kw):
    with _LOCK:
        for k, v in kw.items():
            STATS[k] += v


def install_writer_drop_unknown(ad) -> None:
    """ad = backend.graph.llm_adapters. 작성기 호출만 감싼다(검증기 등 다른 스키마는 그대로)."""
    base = ad._invoke_structured

    def wrapped(schema, **kw):
        result = base(schema, **kw)
        if schema is not ad._DraftPayload or result is None:
            return result
        ids = {c.get("chunk_id") for c in (kw.get("payload") or {}).get("candidate_chunks") or []}
        bad = lambda r: [c for c in r.claims if not set(c.citation_ids).issubset(ids)]
        _bump(drafts_checked=1)
        if not bad(result):
            return result
        kept = [c for c in result.claims if set(c.citation_ids).issubset(ids)]
        if kept:
            _bump(drafts_pruned=1, claims_dropped=len(result.claims) - len(kept))
            return result.model_copy(update={"claims": kept})
        _bump(retries=1)
        again = base(schema, **kw)
        if again is not None and not bad(again):
            return again
        if again is not None:
            kept = [c for c in again.claims if set(c.citation_ids).issubset(ids)]
            if kept:
                _bump(drafts_pruned=1, claims_dropped=len(again.claims) - len(kept))
                return again.model_copy(update={"claims": kept})
        _bump(retry_failed=1)
        return again if again is not None else result  # 원래대로 DRAFT_CITED_UNKNOWN_CHUNK 오류가 난다

    ad._invoke_structured = wrapped


def install_scope_alias(build_module) -> None:
    """build.py가 가져다 쓰는 filter_hits_by_scope를 대응표판으로 바꾼다."""
    import backend.graph.evidence_scope as es

    def filt(question, hits, *, code_snippet=None):
        years = es._YEAR.findall(question)
        kept = [h for h in hits if all(y in es._searchable(h) for y in years)]
        if hits and not kept:
            return [], "SCOPE_YEAR_NOT_IN_EVIDENCE"
        if not es._HANGUL.search(question) or (code_snippet and code_snippet.strip()):
            return kept, None
        ids = [t for t in es._IDENTIFIER.findall(question) if len(t) >= 2 and t.lower() not in es._DOMAIN_WORDS]
        comb = " ".join(es._searchable(h) for h in kept)
        for t in ids:
            flags = 0 if len(t) == 2 else re.IGNORECASE
            if re.search(rf"(?<![A-Za-z0-9]){re.escape(t)}(?![A-Za-z0-9])", comb, flags):
                continue
            if any(a.replace(" ", "") in comb.replace(" ", "") for a in ALIAS.get(t.upper(), [])):
                continue
            return [], "SCOPE_IDENTIFIER_NOT_IN_EVIDENCE"
        return kept, None

    build_module.filter_hits_by_scope = filt
