import pytest

from data.build_chunks import (
    chunk_page_sources,
    pdf_parser_kind,
    select_pdf_pages,
    usable_pdf_text,
)


def test_selects_usable_kisa_text_and_ocr_for_unusable_pages():
    native = [(102, "영어 설명 " + "x" * 210), (103, ""), (104, "유효한 한국어 " + "가" * 220)]
    ocr = [(102, "OCR page 102"), (103, "OCR page 103"), (104, "OCR page 104")]

    pages, sources = select_pdf_pages(native, ocr, r"kisa\crypto\guide.pdf")

    assert pages == [(102, "OCR page 102"), (103, "OCR page 103"), (104, native[2][1])]
    assert sources == [
        {"page": 102, "parser": "pdf-ocr"},
        {"page": 103, "parser": "pdf-ocr"},
        {"page": 104, "parser": "pdf-text"},
    ]
    assert pdf_parser_kind(sources) == "pdf-hybrid"


def test_kisa_page_thresholds_are_inclusive_at_200_chars_and_10_percent_hangul():
    assert usable_pdf_text("가" * 20 + "x" * 180, "kisa/guide.pdf")
    assert not usable_pdf_text("가" * 19 + "x" * 181, "kisa/guide.pdf")
    assert not usable_pdf_text("가" * 199, "kisa/guide.pdf")


def test_non_kisa_page_does_not_require_hangul():
    assert usable_pdf_text("x" * 200, "other/guide.pdf")


def test_page_selection_rejects_count_and_number_mismatches():
    with pytest.raises(ValueError, match="PDF_PAGE_COUNT_MISMATCH"):
        select_pdf_pages([(1, "text")], [], "kisa/guide.pdf")
    with pytest.raises(ValueError, match="PDF_PAGE_NUMBER_MISMATCH"):
        select_pdf_pages([(1, "text")], [(2, "ocr")], "kisa/guide.pdf")


def test_chunk_page_sources_preserves_mixed_page_provenance():
    spans = [{"page": 104, "start": 0, "end": 80}, {"page": 105, "start": 81, "end": 120}]
    sources = [{"page": 104, "parser": "pdf-text"}, {"page": 105, "parser": "pdf-ocr"}]

    assert chunk_page_sources(spans, sources) == [
        {"page": 104, "parser": "pdf-text"},
        {"page": 105, "parser": "pdf-ocr"},
    ]
    assert chunk_page_sources(None, sources) == []
    assert pdf_parser_kind([]) == "pdf"


def test_chunk_page_sources_rejects_missing_provenance():
    with pytest.raises(ValueError, match="PDF_PAGE_SOURCE_MISSING: 104"):
        chunk_page_sources([{"page": 104, "start": 0, "end": 10}], [])
