from app.services.chunking_service import HEADING_RE, ChunkingService

BODY = (
    "The Board of Management shall meet at least once in every three months "
    "and the quorum for a meeting shall be one third of its members."
)


def test_heading_regex_recognises_legal_headings():
    for heading in [
        "CHAPTER I",
        "CHAPTER IV - THE AUTHORITIES OF THE UNIVERSITY",
        "STATUTE 12",
        "ORDINANCE 21",
        "Section 7. Powers of the Vice Chancellor",
        "Statute 3",
        "12. Board of Management",
        "SCHEDULE A",
    ]:
        assert HEADING_RE.fullmatch(heading), heading


def test_heading_regex_rejects_body_sentences():
    for line in [
        "SCHEDULE A provides that the fees are payable in advance.",
        "the student shall apply within 30 days.",
    ]:
        assert not HEADING_RE.fullmatch(line), line


def test_sections_carry_titles_and_pages():
    pages = [
        {"page_number": 1, "text": f"CHAPTER I\nPRELIMINARY\nSection 1. Short title\n{BODY}"},
        {"page_number": 2, "text": f"Section 2. Definitions\n{BODY}\n{BODY}"},
    ]

    chunks = ChunkingService().chunk_pages(pages)

    titles = [chunk["section_title"] for chunk in chunks]
    assert "Section 1. Short title" in titles
    assert "Section 2. Definitions" in titles

    definitions = next(c for c in chunks if c["section_title"] == "Section 2. Definitions")
    assert definitions["page_start"] == 2
    assert definitions["page_end"] == 2

    # The bare "CHAPTER I" banner is folded into the following section
    # instead of becoming a chunk of its own.
    assert all(chunk["text"].strip() != "CHAPTER I" for chunk in chunks)
    assert "CHAPTER I" in chunks[0]["text"]


def test_chunk_indexes_are_contiguous():
    pages = [{"page_number": n, "text": f"Section {n}. Heading {n}\n{BODY}"} for n in range(1, 6)]

    chunks = ChunkingService().chunk_pages(pages)

    assert [c["chunk_index"] for c in chunks] == list(range(len(chunks)))


def test_oversized_section_is_windowed_with_continued_marker():
    long_body = " ".join([BODY] * 30)
    pages = [{"page_number": 4, "text": f"Section 9. Examinations\n{long_body}"}]

    chunks = ChunkingService().chunk_pages(pages)

    assert len(chunks) > 1
    assert all(len(c["text"]) <= ChunkingService.MAX_CHUNK_CHARS + 100 for c in chunks)
    assert chunks[1]["text"].startswith("Section 9. Examinations (continued)")
    assert all(c["section_title"] == "Section 9. Examinations" for c in chunks)


def test_section_spanning_pages_reports_the_range():
    pages = [
        {"page_number": 10, "text": f"Section 4. Fees\n{BODY}"},
        {"page_number": 11, "text": BODY},
    ]

    chunks = ChunkingService().chunk_pages(pages)

    assert chunks[0]["page_start"] == 10
    assert chunks[-1]["page_end"] == 11


def test_empty_document_yields_no_chunks():
    assert ChunkingService().chunk_pages([{"page_number": 1, "text": "   "}]) == []
