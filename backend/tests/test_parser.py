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


def test_text_file_keeps_printed_page_numbers(tmp_path):
    # A rule book saved from PDF as text: each page opens with its number.
    body = "The Board shall meet at least thrice a year.\n"
    text = "1\nACT\n" + body + "\n2\n" + body + "Items:\n2\n3\n" + "\n3\n" + body
    path = tmp_path / "rules.txt"
    path.write_bytes(text.replace("\n", "\r\n").encode("utf-8"))

    pages = ParserService().extract(str(path))

    assert [page["page_number"] for page in pages] == [1, 2, 3]
    assert pages[0]["text"].startswith("ACT")
    # The list item "2" and "3" inside page 2 did not start new pages.
    assert "Items:" in pages[1]["text"]
    assert "\r" not in pages[2]["text"]


def test_text_file_without_page_numbers_stays_one_page(tmp_path):
    path = tmp_path / "notes.txt"
    path.write_text("Section 1. Scope\nThis applies to all students.\n", encoding="utf-8")

    pages = ParserService().extract(str(path))

    assert len(pages) == 1
    assert pages[0]["page_number"] is None
