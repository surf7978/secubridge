from backend.graph.evidence_scope import filter_hits_by_scope


def _hit(text, title="안내서(2021).pdf"):
    return {"chunk": {"text": text, "document_title": title, "document_version": None}}


def test_year_not_in_evidence_removes_all_hits():
    kept, reason = filter_hits_by_scope("2014년 기준의 보관 기간은?", [_hit("접속기록은 1년 보관")])
    assert kept == [] and reason == "SCOPE_YEAR_NOT_IN_EVIDENCE"


def test_year_in_document_title_keeps_hit():
    hit = _hit("접속기록은 1년 보관", title="안내서(2014).pdf")
    assert filter_hits_by_scope("2014년 기준의 보관 기간은?", [hit]) == ([hit], None)


def test_only_hits_with_the_year_survive():
    match, other = _hit("2019년 개정"), _hit("개정 없음")
    assert filter_hits_by_scope("2019년 규칙은?", [match, other]) == ([match], None)


def test_missing_identifier_rejects_even_when_other_text_matches():
    kept, reason = filter_hits_by_scope("ISO 27001 절차는?", [_hit("ISMS-P 인증 심사 절차")])
    assert kept == [] and reason == "SCOPE_IDENTIFIER_NOT_IN_EVIDENCE"


def test_identifier_must_match_as_a_whole_word():
    kept, _ = filter_hits_by_scope("Go 가이드는?", [_hit("Google 가이드")])
    assert kept == []


def test_identifier_found_in_any_surviving_hit_and_case_insensitive():
    first, second = _hit("spotbugs 설정"), _hit("PMD 설정")
    assert filter_hits_by_scope("SpotBugs와 PMD 차이는?", [first, second]) == ([first, second], None)


def test_domain_word_does_not_require_evidence():
    hit = _hit("PreparedStatement를 사용한다")
    assert filter_hits_by_scope("Java 코드에서 조치는?", [hit]) == ([hit], None)


def test_question_without_year_or_identifier_passes():
    hit = _hit("입력값을 검증한다")
    assert filter_hits_by_scope("입력값 검증은?", [hit]) == ([hit], None)


def test_english_question_checks_year_only():
    hit = _hit("Use parameter binding")
    assert filter_hits_by_scope("How should Java SQL input values be handled?", [hit]) == ([hit], None)


def test_question_about_supplied_code_checks_year_only():
    hit = _hit("입력값을 검증한다")
    assert filter_hits_by_scope("userId 처리는?", [hit], code_snippet="String userId;") == ([hit], None)


def test_two_letter_identifier_is_case_sensitive():
    kept, _ = filter_hits_by_scope("Go 가이드는?", [_hit("you should go to the page")])
    assert kept == []
