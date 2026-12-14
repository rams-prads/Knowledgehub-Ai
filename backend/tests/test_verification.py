from app.services.verification_service import VerificationService, cited_pages, extract_quotes
from tests.helpers import fake_chunk

PROVISION = (
    "The Vice Chancellor shall be appointed by the Chancellor from a panel of "
    "not less than three persons recommended by the Committee."
)


def hits():
    return [
        fake_chunk(0, PROVISION, section_title="Section 11", page_start=7, page_end=7),
        fake_chunk(1, "Every appeal shall be filed within fifteen days of the order.", section_title="Ordinance 20", page_start=8, page_end=8),
    ]


def test_extracts_blockquotes_without_citation_lines():
    answer = "Answer.\n\n> The Vice Chancellor shall be\n> appointed by the Chancellor.\n> — Section 11 (x.pdf, p. 7)\n\nMore."

    assert extract_quotes(answer) == ["The Vice Chancellor shall be appointed by the Chancellor."]


def test_exact_quote_is_verified_with_its_location():
    answer = f"Yes.\n\n> {PROVISION}\n\n— Section 11 (constitution.pdf, p. 7)"

    result = VerificationService().verify(answer, hits())

    assert result["status"] == "verified"
    assert result["quotes_verified"] == 1
    assert result["quotes"][0]["page_start"] == 7
    assert result["ungrounded_pages"] == []


def test_formatting_differences_do_not_count():
    answer = "> The Vice-Chancellor **shall** be appointed by the Chancellor from a panel of not less than three persons"

    result = VerificationService().verify(answer, hits())

    assert result["quotes"][0]["status"] == "verified"


def test_altered_quote_is_flagged():
    answer = "> The Vice Chancellor may be removed by the Board of Management at any time without notice."

    result = VerificationService().verify(answer, hits())

    assert result["status"] == "warning"
    assert result["quotes"][0]["status"] == "unverified"


def test_ellipsis_fragments_match_separately():
    answer = "> The Vice Chancellor shall be appointed by the Chancellor … recommended by the Committee."

    assert VerificationService().verify(answer, hits())["quotes"][0]["status"] == "verified"


def test_invented_page_is_reported():
    answer = "See Section 11 (constitution.pdf, p. 7) and Ordinance 20 (constitution.pdf, p. 99)."

    result = VerificationService().verify(answer, hits())

    assert result["ungrounded_pages"] == [99]
    assert result["status"] == "warning"


def test_quote_across_two_chunks():
    chunks = [
        fake_chunk(0, "The Board shall meet at least once", page_start=1, page_end=1),
        fake_chunk(1, "in every three months and keep minutes.", page_start=1, page_end=1),
    ]

    answer = "> The Board shall meet at least once in every three months and keep minutes."

    assert VerificationService().verify(answer, chunks)["quotes"][0]["status"] == "verified"


def test_page_citation_parsing():
    assert cited_pages("(x.pdf, pp. 12-14) and Page 3, p.7") == {3, 7, 12, 13, 14}
