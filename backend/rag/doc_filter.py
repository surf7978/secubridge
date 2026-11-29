"""D3 메타데이터 필터: 질문 키워드로 문서군을 고르고 그 안에서만 검색한다 (사전 등록 #3).

문서군은 source_path로 정한다. 규칙에 걸린 문서군의 합집합만 남기고, 걸린 규칙이 없으면 필터하지 않는다.
규칙은 문서군이 다루는 내용 기준으로 썼지만 작성자가 v1 질문을 본 뒤에 썼으므로 v2 새 문항으로 다시 확인한다.
"""
import re
import unicodedata

GROUPS = {
    "law": lambda p: p.startswith("law/"),
    "privacy": lambda p: p.startswith("kisa/privacy/"),
    "crypto": lambda p: p.startswith("kisa/crypto/"),
    "audit": lambda p: p.startswith("nia/"),
    "mobile": lambda p: "모바일" in p,
    "egov": lambda p: p.startswith(("egovframe-docs/", "mybatis/")),
    "secure": lambda p: p.startswith(("kisa/guideline/", "kisa/repost/")),
}

# (질문 패턴, 남길 문서군)
RULES = [
    (r"개인정보", {"privacy", "law"}),
    (r"암호|키\s?길이|RSA|AES|SEED|해시|전자서명", {"crypto", "secure"}),
    (r"감리", {"audit", "law"}),
    (r"모바일|앱", {"mobile"}),
    (r"표준\s?프레임워크|eGov|MyBatis|iBatis|Spring|매퍼", {"egov", "secure"}),
    (r"약점|시큐어\s?코딩|취약점|개발보안|진단", {"secure", "law"}),
    (r"법령|법률|시행령|지침|고시|별표|규정|(?<![방기문해불])법(?!인)", {"law"}),
]


def route(question: str) -> set[str]:
    hit = set()
    for pat, groups in RULES:
        if re.search(pat, question, re.IGNORECASE):
            hit |= groups
    return hit


def allowed(source_path: str, groups: set[str]) -> bool:
    # 코퍼스 경로 일부가 NFD(macOS)라 NFC로 맞춰 비교한다.
    path = unicodedata.normalize("NFC", source_path)
    return not groups or any(GROUPS[g](path) for g in groups)
