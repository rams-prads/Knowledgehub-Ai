"""Small builders shared by the unit tests."""

from types import SimpleNamespace


def fake_chunk(
    chunk_index,
    text="",
    document_id="doc_a",
    section_title=None,
    page_start=None,
    page_end=None,
    filename="constitution.pdf",
):
    """A stand-in for a Chunk row with just the attributes services read."""

    return SimpleNamespace(
        id=f"{document_id}:{chunk_index}",
        document_id=document_id,
        chunk_index=chunk_index,
        text=text,
        section_title=section_title,
        page_start=page_start,
        page_end=page_end,
        document=SimpleNamespace(original_filename=filename),
    )


def make_pdf(path, pages):
    """Write a simple text PDF, one string per page."""

    import fitz

    document = fitz.open()

    for text in pages:
        page = document.new_page()
        page.insert_text((50, 60), text, fontsize=10)

    document.save(path)
    document.close()

    return path
