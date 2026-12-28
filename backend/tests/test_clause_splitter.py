"""Cutting long sections at sub-clauses and sentences."""

import re

from app.services.chunking_service import ChunkingService
from app.services.clause_splitter import ClauseSplitter

SECTION = """11. Criteria for Passing Courses, Marks and Promotion
11.1 (a) The maximum marks in a course shall be 100. """ + "The marks are fixed by the scheme of the programme. " * 9 + """
(b) The passing marks shall not be less than 40 percent. """ + "They are the same for every course of the programme. " * 9 + """
11.2 A student may apply, within two weeks from the date of the result, for re-checking. """ + "Re-checking means verifying the totalling. " * 9 + """
11.3 (i) A student obtaining less shall re-appear as mentioned in clause
4.3. The Registrar, Prof. A. K. Rao, keeps the list. """ + "The student pays the fee that the University has set. " * 9 + """
(ii) Promotion Policy
(i) A student will be promoted with 50% of the credits. """ + "Credits are counted for the year that has just ended. " * 9 + """
(ii) All such students shall take an academic break. """ + "The break is counted from the day of the result itself. " * 9 + """
(iii) Final Year Supplementary Examinations. """ + "They are held after the final result has been declared. " * 9


def pieces(text=SECTION):
    return [(text[a:b], where) for a, b, where in ClauseSplitter().split(text)]


def test_slices_cover_the_section_in_order():

    spans = ClauseSplitter().split(SECTION)

    assert "".join(SECTION[a:b] for a, b, _ in spans) == SECTION
    assert all(len(SECTION[a:b]) <= 1750 for a, b, _ in spans)
    assert len(spans) >= 4


def test_no_passage_starts_in_the_middle_of_a_sentence():

    for text, _ in pieces()[1:]:
        assert re.match(r"\s*(\d+\.\d|\(|[A-Z])", text), text[:60]


def test_a_reference_is_not_taken_for_a_clause():
    """"as mentioned in clause\\n4.3. The Registrar" stays in one piece, and
    a name with initials does not end a sentence."""

    units = ClauseSplitter().units(SECTION)
    starts = [SECTION[u.start:u.start + 12] for u in units]

    assert not any(s.startswith("4.3.") for s in starts)
    assert not any(s.startswith(("A. K.", "K. Rao", "Rao")) for s in starts)


def test_a_list_inside_a_list_keeps_its_place():

    where = {SECTION[u.start:u.start + 9]: u.path for u in ClauseSplitter().units(SECTION) if u.own}

    assert where["(ii) Prom"] == ("11.3", "(ii)")
    assert where["(ii) All "] == ("11.3", "(ii)", "(ii)")


def test_an_unclear_place_is_left_out_of_the_label():
    """After "(ii) ... (ii)", an "(iii)" could belong to either list."""

    labels = {text.strip()[:9]: where for text, where in pieces()}

    assert labels.get("(iii) Fin", "11.3") == "11.3"


def test_a_lost_count_is_not_guessed():

    text = "4.1 First. " + "Words here. " * 60 + "\n(g) A stray letter. " + "More words. " * 90
    paths = [u.path for u in ClauseSplitter().units(text) if u.own]

    assert paths[-1] == ("4.1", "")


def test_a_table_without_full_stops_is_cut_at_line_ends():

    text = "4. Fees\n" + "\n".join(f"Programme {n} security deposit refundable Rs {n}000" for n in range(120))

    for piece, _ in pieces(text)[:-1]:
        assert piece.endswith("\n")


def test_pages_and_labels_in_the_chunks():

    half = SECTION.index("11.3 (i)")
    pages = [
        {"page_number": 155, "page_index": 1, "text": "ORDINANCE 10: Conduct of Examinations\n" + SECTION[:half]},
        {"page_number": 156, "page_index": 2, "text": SECTION[half:]},
    ]
    chunks = ChunkingService("clauses").chunk_pages(pages)
    later = [c for c in chunks if "(continued)" in c["text"]]

    assert later and all("11. Criteria" in c["text"].split("\n")[0] for c in later)

    # A heading added on top must not push the page range onto the next
    # page, so each range is checked against where the words really are.
    for chunk in chunks:
        body = chunk["text"].split("(continued)\n")[-1]
        assert (chunk["page_start"] == 155) == (body[:25] in pages[0]["text"])
        assert (chunk["page_end"] == 156) == (body[-25:] in pages[1]["text"])


def test_the_old_way_is_still_the_default():

    chunks = ChunkingService().chunk_pages([{"page_number": 1, "page_index": 1, "text": SECTION}])

    assert max(len(c["text"]) for c in chunks) <= 1300
