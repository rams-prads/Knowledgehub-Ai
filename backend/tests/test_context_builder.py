from app.services.context_builder_service import ContextBuilderService
from tests.helpers import fake_chunk


def test_contiguous_chunks_in_one_section_become_one_block():
    chunks = [
        (fake_chunk(1, "beta text", section_title="Section 2", page_start=3, page_end=3), 0.2),
        (fake_chunk(0, "alpha text", section_title="Section 2", page_start=2, page_end=3), 0.1),
    ]

    context = ContextBuilderService().build_context(chunks)

    assert context.count("[Document:") == 1
    assert "Section: Section 2 | Pages: 2-3" in context
    assert context.index("alpha text") < context.index("beta text")


def test_runs_break_at_section_boundaries():
    chunks = [
        (fake_chunk(0, "one", section_title="Section 1", page_start=1, page_end=1), 0.1),
        (fake_chunk(1, "two", section_title="Section 2", page_start=1, page_end=1), 0.1),
    ]

    context = ContextBuilderService().build_context(chunks)

    assert context.count("[Document:") == 2
    assert "Section: Section 1 | Page: 1]" in context


def test_sliding_window_overlap_is_removed():
    first = "The quorum shall be one third of the members present and voting."
    second = "present and voting. A member may not vote by proxy."
    chunks = [
        (fake_chunk(0, first, section_title="S"), 0.1),
        (fake_chunk(1, second, section_title="S"), 0.1),
    ]

    context = ContextBuilderService().build_context(chunks)

    assert context.count("present and voting.") == 1


def test_budget_drops_whole_trailing_runs():
    chunks = [
        (fake_chunk(0, "a" * 100, section_title="S1"), 0.1),
        (fake_chunk(5, "b" * 100, section_title="S2"), 0.1),
    ]

    context = ContextBuilderService().build_context(chunks, max_characters=180)

    assert "a" * 100 in context
    assert "b" * 100 not in context


def test_budget_drops_the_least_relevant_not_the_last_in_the_document():
    # Best match first: it sits at the end of the document.
    chunks = [
        (fake_chunk(50, "penalty " * 60, section_title="S50"), 0.1),
        (fake_chunk(3, "notice " * 60, section_title="S3"), 0.2),
        (fake_chunk(1, "filler " * 60, section_title="S1"), 0.3),
    ]

    context = ContextBuilderService().build_context(chunks, max_characters=1300)

    assert "S50" in context and "S3" in context
    assert "S1 " not in context and "filler" not in context
    # What is kept reads in document order.
    assert context.index("S3") < context.index("S50")
