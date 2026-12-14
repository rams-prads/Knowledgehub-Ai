from app.services.parser_service import ParserService
from tests.helpers import make_pdf


def test_clean_text_keeps_exponents_and_folds_ligatures():
    cleaned = ParserService()._clean_text("x² + y₁ = ﬁnal ½\n\ttab")

    assert "x^2" in cleaned
    assert "y_1" in cleaned
    assert "final" in cleaned
    assert "1/2" in cleaned
    assert "\n\t" in cleaned


def test_clean_text_drops_junk_glyphs():
    cleaned = ParserService()._clean_text("abc�d​e")

    assert cleaned == "abcde"


def test_extract_pages_reads_every_page(tmp_path):
    pdf = make_pdf(tmp_path / "sample.pdf", ["Section 1. First page", "Section 2. Second page"])

    pages = ParserService().extract_pages(str(pdf))

    assert [p["page_number"] for p in pages] == [1, 2]
    assert "First page" in pages[0]["text"]
    assert "Second page" in pages[1]["text"]
