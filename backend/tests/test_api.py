"""End-to-end API tests against a real PostgreSQL + pgvector database.

Models are replaced by small fakes (see conftest.py) so these run offline
and fast, while everything else is real: migrations, upload, parsing,
chunking, SQL search, fusion, reranking, streaming and verification.
"""

import json

import pytest

from tests.helpers import make_pdf

pytestmark = pytest.mark.db

PAGES = [
    "Section 1. Admission\nStudents are admitted on merit through the entrance examination held each year.",
    "Section 2. Attendance\nEvery student shall maintain a minimum attendance of seventy five percent in each course.",
    "Section 3. Leave of absence\nA student may apply to the Dean for leave of absence for medical reasons up to thirty days.",
    "Section 4. Examinations\nThe Controller of Examinations shall publish results within forty five days of the last examination.",
]


def upload(client, path, name=None, content_type="application/pdf"):
    with open(path, "rb") as handle:
        response = client.post(
            "/api/documents/upload",
            files=[("files", (name or path.name, handle, content_type))],
        )

    assert response.status_code == 200, response.text
    return response.json()[0]


@pytest.fixture()
def rules(client, tmp_path):
    pdf = make_pdf(tmp_path / "constitution.pdf", PAGES)
    document = upload(client, pdf)

    stored = client.get(f"/api/documents/{document['id']}").json()
    assert stored["status"] == "ready", stored
    return stored


def stream_events(response):
    events = []

    for block in response.text.split("\n\n"):
        lines = dict(
            line.split(": ", 1) for line in block.splitlines() if ": " in line
        )

        if "event" in lines:
            events.append((lines["event"], json.loads(lines.get("data", "{}"))))

    return events


def test_upload_indexes_and_reports_metadata(client, rules):
    assert rules["file_type"] == "pdf"
    assert rules["page_count"] == 4
    assert rules["chunk_count"] >= 4

    listed = client.get("/api/documents").json()
    assert [d["id"] for d in listed] == [rules["id"]]


def test_same_file_twice_is_not_indexed_again(client, rules, tmp_path):
    copy = tmp_path / "copy.pdf"
    copy.write_bytes((tmp_path / "constitution.pdf").read_bytes())
    again = upload(client, copy)

    assert again["id"] == rules["id"]
    assert again["duplicate"] is True
    assert len(client.get("/api/documents").json()) == 1


def test_unsupported_file_type_is_refused(client, tmp_path):
    path = tmp_path / "notes.exe"
    path.write_bytes(b"MZ")

    with open(path, "rb") as handle:
        response = client.post(
            "/api/documents/upload",
            files=[("files", ("notes.exe", handle, "application/octet-stream"))],
        )

    assert response.status_code == 415


def test_search_finds_the_right_section(client, rules):
    response = client.post("/api/search", json={"query": "medical leave of absence Dean"})

    assert response.status_code == 200, response.text
    sources = response.json()
    assert sources
    assert "Leave of absence" in (sources[0]["section_title"] or "")
    assert sources[0]["page_start"] == 3
    assert sources[0]["page_index"] == 3


def test_reference_search_matches_section_number(client, rules):
    response = client.post("/api/search", json={"query": "What does Section 4 say?"})

    sources = response.json()
    titles = [s["section_title"] or "" for s in sources if not s["is_neighbor"]]
    assert any("Section 4" in title for title in titles), titles


def test_chat_answers_with_verified_quote(client, rules, fake_models):
    response = client.post(
        "/api/chat",
        json={"query": "How long can a student take medical leave of absence?"},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert "thirty days" in body["answer"]
    assert body["sources"]
    assert body["verification"]["status"] == "verified"
    assert body["verification"]["quotes_verified"] == 1
    assert body["confidence"]["found"] is True


def test_unrelated_question_gets_not_found_without_llm(client, rules, fake_models):
    response = client.post(
        "/api/chat",
        json={"query": "Recipe for chocolate cake frosting"},
    )

    body = response.json()
    assert body["sources"] == []
    assert "couldn't find" in body["answer"].lower()
    assert fake_models.calls == []


def test_follow_up_uses_history_for_search(client, rules, fake_models):
    history = [
        {"role": "user", "content": "What is the minimum attendance for each course?"},
        {"role": "assistant", "content": "Seventy five percent (Section 2)."},
    ]

    response = client.post(
        "/api/chat",
        json={"query": "and what about it?", "history": history},
    )

    body = response.json()
    assert body["query"]["standalone"] != "and what about it?"
    assert any("Attendance" in (s["section_title"] or "") for s in body["sources"])
    assert fake_models.calls[-1]["history"], "history must reach the model"


def test_stream_sends_stages_then_answer(client, rules):
    response = client.post(
        "/api/chat/stream",
        json={"query": "When does the Controller of Examinations publish results?", "mode": "dispute"},
    )

    assert response.status_code == 200
    events = stream_events(response)
    names = [name for name, _ in events]

    assert names[0] == "status"
    assert "sources" in names
    assert "delta" in names
    assert "verification" in names
    assert names[-1] == "done"

    answer = "".join(data["text"] for name, data in events if name == "delta")
    assert "forty five days" in answer


def test_stream_drops_a_half_answer_when_gemini_writes_it_again(client, rules, fake_models, monkeypatch):
    from app.providers.gemini_provider import RESTART

    original = fake_models.generate_stream

    def drops_once(prompt, system=None, history=None, models=None, deadline=None, silence=None):
        yield "The Controller publishes results within ninety"
        yield RESTART
        yield from original(prompt, system=system, history=history, models=models)

    monkeypatch.setattr(fake_models, "generate_stream", drops_once)

    response = client.post(
        "/api/chat/stream",
        json={"query": "When does the Controller of Examinations publish results?"},
    )
    events = stream_events(response)
    names = [name for name, _ in events]

    assert "reset" in names
    after_reset = names[names.index("reset"):]
    answer = "".join(data["text"] for name, data in events[names.index("reset"):] if name == "delta")

    # Only the rewritten answer counts: the dropped half is not repeated,
    # saved or checked.
    assert "forty five days" in answer
    assert "ninety" not in answer
    assert after_reset[-1] == "done"

    saved = client.get(f"/api/conversations/{events[-1][1]['conversation_id']}").json()
    assert "ninety" not in saved["messages"][-1]["content"]


def test_database_health_reports_region_and_round_trip(client):
    body = client.get("/api/health/db").json()

    assert body["status"] == "healthy"
    assert body["region"] == "local"
    assert body["db_round_trip_ms"] >= 0


def test_outline_chunks_and_file(client, rules):
    document_id = rules["id"]

    outline = client.get(f"/api/documents/{document_id}/outline").json()
    assert [entry["section_title"] for entry in outline][:4] == [
        "Section 1. Admission",
        "Section 2. Attendance",
        "Section 3. Leave of absence",
        "Section 4. Examinations",
    ]

    chunks = client.get(f"/api/documents/{document_id}/chunks?start=0&limit=2").json()
    assert [c["chunk_index"] for c in chunks] == [0, 1]

    pdf = client.get(f"/api/documents/{document_id}/file")
    assert pdf.status_code == 200
    assert pdf.headers["content-type"] == "application/pdf"
    assert pdf.content.startswith(b"%PDF")


def test_rename_reindex_and_delete(client, rules):
    document_id = rules["id"]

    renamed = client.patch(
        f"/api/documents/{document_id}", json={"original_filename": "Rules 2026.pdf"}
    )
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["original_filename"] == "Rules 2026.pdf"

    reindexed = client.post(f"/api/documents/{document_id}/reindex")
    assert reindexed.status_code == 200, reindexed.text
    after = client.get(f"/api/documents/{document_id}").json()
    assert after["status"] == "ready"
    assert after["chunk_count"] == rules["chunk_count"]

    assert client.delete(f"/api/documents/{document_id}").status_code == 204
    assert client.get(f"/api/documents/{document_id}").status_code == 404
    assert client.post("/api/search", json={"query": "attendance"}).json() == []


def test_word_and_text_files_are_indexed(client, tmp_path):
    import docx

    word = docx.Document()
    word.add_paragraph("Section 9. Hostel rules")
    word.add_paragraph("Residents shall return to the hostel before ten in the evening.")
    table = word.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Fine"
    table.cell(0, 1).text = "Amount"
    table.cell(1, 0).text = "Late return"
    table.cell(1, 1).text = "Five hundred rupees"
    word.save(tmp_path / "hostel.docx")

    text = tmp_path / "library.txt"
    text.write_text("Section 12. Library\nBooks may be borrowed for fourteen days.\n")

    docx_doc = upload(
        client,
        tmp_path / "hostel.docx",
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    text_doc = upload(client, text, content_type="text/plain")

    for document in (docx_doc, text_doc):
        stored = client.get(f"/api/documents/{document['id']}").json()
        assert stored["status"] == "ready", stored
        assert stored["chunk_count"] >= 1

    sources = client.post(
        "/api/search", json={"query": "fine for late return to hostel"}
    ).json()
    assert sources and "Five hundred rupees" in sources[0]["text"]


def test_info_reports_configuration(client):
    info = client.get("/api/info").json()

    assert info["llm_configured"] is True
    assert info["reranker"]


def test_chat_is_saved_and_continues_from_history(client, rules, fake_models):
    first = client.post(
        "/api/chat",
        json={"query": "What is the minimum attendance for each course?"},
    ).json()

    conversation_id = first["conversation_id"]
    assert first["message_id"]

    # No history sent: the server uses the saved conversation.
    events = stream_events(
        client.post(
            "/api/chat/stream",
            json={"query": "and what about it?", "conversation_id": conversation_id},
        )
    )
    done = dict(events)["done"]
    assert done["conversation_id"] == conversation_id
    assert fake_models.calls[-1]["history"][0].content.startswith("What is the minimum")

    listed = client.get("/api/conversations").json()
    assert [c["id"] for c in listed] == [conversation_id]
    assert listed[0]["message_count"] == 4
    assert listed[0]["title"] == "What is the minimum attendance for each course?"

    detail = client.get(f"/api/conversations/{conversation_id}").json()
    assert [m["role"] for m in detail["messages"]] == ["user", "assistant"] * 2
    assert detail["messages"][1]["sources"]
    assert detail["messages"][1]["verification"]["status"] == "verified"

    found = client.get("/api/conversations", params={"q": "seventy five"}).json()
    assert [c["id"] for c in found] == [conversation_id]
    assert client.get("/api/conversations", params={"q": "nothing like this"}).json() == []


def test_unsaved_chat_leaves_no_history(client, rules):
    body = client.post(
        "/api/chat", json={"query": "minimum attendance", "save": False}
    ).json()

    assert "conversation_id" not in body
    assert client.get("/api/conversations").json() == []


def test_feedback_rename_export_and_delete(client, rules):
    body = client.post(
        "/api/chat", json={"query": "How long is medical leave of absence?", "mode": "dispute"}
    ).json()
    conversation_id, message_id = body["conversation_id"], body["message_id"]

    rated = client.post(
        f"/api/messages/{message_id}/feedback",
        json={"rating": -1, "comment": "Missed the proviso"},
    )
    assert rated.status_code == 200, rated.text
    assert rated.json()["rating"] == -1

    summary = client.get("/api/feedback").json()
    assert summary["not_helpful"] == 1
    assert summary["recent_not_helpful"][0]["question"] == "How long is medical leave of absence?"

    assert client.post(
        "/api/messages/msg_missing/feedback", json={"rating": 1}
    ).status_code == 404

    renamed = client.patch(f"/api/conversations/{conversation_id}", json={"title": "Leave dispute"})
    assert renamed.json()["title"] == "Leave dispute"

    markdown = client.get(f"/api/conversations/{conversation_id}/export?format=md")
    assert markdown.status_code == 200
    assert 'filename="Leave dispute.md"' in markdown.headers["content-disposition"]
    assert "## Question (dispute analysis)" in markdown.text
    assert "Section 3. Leave of absence (constitution.pdf, p. 3)" in markdown.text

    word = client.get(f"/api/conversations/{conversation_id}/export?format=docx")
    assert word.status_code == 200
    assert word.content[:2] == b"PK"

    assert client.delete(f"/api/conversations/{conversation_id}").status_code == 204
    assert client.get(f"/api/conversations/{conversation_id}").status_code == 404


def test_file_copy_in_database_survives_a_wiped_disk(client, tmp_path, monkeypatch):
    from pathlib import Path

    from app.core.config import settings

    monkeypatch.setattr(settings, "STORE_FILES_IN_DB", True)
    pdf = make_pdf(tmp_path / "statutes.pdf", PAGES)
    document = upload(client, pdf)

    # A free host restarts with an empty disk.
    stored = client.get(f"/api/documents/{document['id']}").json()
    for path in Path(settings.UPLOAD_DIR).iterdir():
        path.unlink()

    served = client.get(f"/api/documents/{document['id']}/file")
    assert served.status_code == 200
    assert served.content == pdf.read_bytes()

    assert client.post(f"/api/documents/{document['id']}/reindex").status_code == 200
    assert client.get(f"/api/documents/{document['id']}").json()["chunk_count"] == stored["chunk_count"]

    assert client.delete(f"/api/documents/{document['id']}").status_code == 204


def test_missing_file_without_database_copy_is_reported(client, rules):
    from pathlib import Path

    from app.core.config import settings

    for path in Path(settings.UPLOAD_DIR).iterdir():
        path.unlink()

    assert client.get(f"/api/documents/{rules['id']}/file").status_code == 404
    assert client.post(f"/api/documents/{rules['id']}/reindex").status_code == 410


def test_upload_in_parts_rebuilds_the_file(client, tmp_path):
    """Hosts like Vercel cap request bodies, so large files arrive in
    pieces and are put back together on the server."""

    data = make_pdf(tmp_path / "rules.pdf", PAGES).read_bytes()
    upload_id = "ab" * 16
    pieces = [data[i:i + 700] for i in range(0, len(data), 700)]

    # Out of order, as parallel or retried requests could arrive.
    for index in reversed(range(len(pieces))):
        response = client.put(
            f"/api/documents/uploads/{upload_id}/parts/{index}",
            content=pieces[index],
            headers={"Content-Type": "application/octet-stream"},
        )
        assert response.status_code == 204, response.text

    response = client.post(
        f"/api/documents/uploads/{upload_id}/complete",
        json={"filename": "rules.pdf", "parts": len(pieces)},
    )
    assert response.status_code == 200, response.text
    document = response.json()[0]

    stored = client.get(f"/api/documents/{document['id']}").json()
    assert stored["status"] == "ready"
    assert stored["page_count"] == 4
    assert client.get(f"/api/documents/{document['id']}/file").content == data


def test_upload_in_parts_refuses_missing_pieces(client):
    upload_id = "cd" * 16
    client.put(f"/api/documents/uploads/{upload_id}/parts/1", content=b"x")

    response = client.post(
        f"/api/documents/uploads/{upload_id}/complete",
        json={"filename": "rules.pdf", "parts": 2},
    )
    assert response.status_code == 400


def test_upload_id_must_be_plain_hex(client):
    response = client.put("/api/documents/uploads/..%2Fetc/parts/0", content=b"x")
    assert response.status_code in (400, 404, 405)


def test_inline_processing_returns_finished_documents(client, tmp_path, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "PROCESS_INLINE", True)
    document = upload(client, make_pdf(tmp_path / "rules.pdf", PAGES))

    assert document["status"] == "ready"
    assert document["chunk_count"] >= 4


def test_long_book_is_indexed_over_several_requests(client, tmp_path, monkeypatch):
    """On a serverless host one request stops after a time budget; the
    browser calls /continue until the document is ready."""

    from app.core.config import settings

    monkeypatch.setattr(settings, "PROCESS_INLINE", True)
    monkeypatch.setattr(settings, "INDEX_TIME_BUDGET_SECONDS", 0)
    monkeypatch.setattr(settings, "EMBED_BATCH_SIZE", 2)

    book = tmp_path / "book.txt"
    book.write_text("\n\n".join(
        f"Section {n}. Rule {n}\nThe rule number {n} applies to every student in every term."
        for n in range(1, 8)
    ))

    first = upload(client, book, content_type="text/plain")
    assert first["status"] == "processing"
    assert first["chunk_count"] >= 7
    assert first["indexed_count"] == 2

    for _ in range(20):
        state = client.post(f"/api/documents/{first['id']}/continue").json()
        if state["status"] == "ready":
            break

    assert state["status"] == "ready"
    assert state["chunk_count"] == first["chunk_count"]
    assert state["indexed_count"] == state["chunk_count"]
    assert client.post("/api/search", json={"query": "rule number 5"}).json()


def test_a_restart_does_not_fail_a_book_that_is_half_indexed(client, tmp_path, monkeypatch):
    """A new serverless instance starting up must leave a half-indexed
    book alone, because the library page resumes it with /continue."""

    from datetime import datetime, timedelta

    import main
    from app.core.config import settings
    from app.database.database import SessionLocal
    from app.models.document import Document

    monkeypatch.setattr(settings, "PROCESS_INLINE", True)
    monkeypatch.setattr(settings, "INDEX_TIME_BUDGET_SECONDS", 0)
    monkeypatch.setattr(settings, "EMBED_BATCH_SIZE", 2)

    book = tmp_path / "book.txt"
    book.write_text("\n\n".join(
        f"Section {n}. Rule {n}\nThe rule number {n} applies to every student in every term."
        for n in range(1, 8)
    ))
    first = upload(client, book, content_type="text/plain")
    assert first["status"] == "processing"

    db = SessionLocal()
    try:
        document = db.get(Document, first["id"])
        document.uploaded_at = datetime.utcnow() - timedelta(hours=1)
        db.commit()

        assert main.mark_stuck_documents(db) == 0
        db.refresh(document)
        assert document.status == "processing"
    finally:
        db.close()

    for _ in range(20):
        state = client.post(f"/api/documents/{first['id']}/continue").json()
        if state["status"] == "ready":
            break
    assert state["status"] == "ready"


def scanned_pdf(path, pages):
    """A PDF whose pages are pictures of text, like a scanner makes."""

    import fitz

    pdf = fitz.open()

    for words in pages:
        picture = fitz.open()
        page = picture.new_page(width=595, height=842)
        page.insert_textbox(fitz.Rect(50, 60, 545, 800), words, fontsize=14)
        image = page.get_pixmap(dpi=150).tobytes("png")
        target = pdf.new_page(width=595, height=842)
        target.insert_image(target.rect, stream=image)

    pdf.save(path)
    return path


def test_scanned_pdf_is_read_with_ocr_over_several_requests(client, tmp_path, monkeypatch):
    """Each scanned page goes to the vision model (faked here), is saved as
    soon as it is read, and indexing resumes with /continue until done."""

    from app.core.config import settings
    from app.services.ocr_service import ENGINE_GEMINI, OcrService, PageReading

    monkeypatch.setattr(settings, "PROCESS_INLINE", True)
    monkeypatch.setattr(settings, "OCR_MODE", "auto")
    monkeypatch.setattr(settings, "OCR_CONCURRENCY", 1)
    # No time at all: every request reads one page and stops.
    monkeypatch.setattr(settings, "INDEX_TIME_BUDGET_SECONDS", 0)

    import app.services.document_service as document_service

    monkeypatch.setattr(document_service, "OCR_TAIL_SECONDS", 0)
    monkeypatch.setattr(document_service.time, "monotonic", _clock())

    read = []

    def fake_read_image(self, image, tesseract_text, started=None):
        read.append(tesseract_text)
        # The vision model's reading: the page text as Tesseract saw it.
        return PageReading(text=tesseract_text, engine=ENGINE_GEMINI, model="fake", agreement=1.0)

    monkeypatch.setattr(OcrService, "read_image", fake_read_image)

    pdf = scanned_pdf(tmp_path / "minutes.pdf", PAGES[:3])
    first = upload(client, pdf)

    assert first["status"] == "processing"
    assert first["scanned_pages"] == 3
    assert 1 <= first["pages_read"] < 3

    for _ in range(10):
        state = client.post(f"/api/documents/{first['id']}/continue").json()
        if state["status"] == "ready":
            break

    assert state["status"] == "ready", state
    assert state["pages_read"] == 3
    assert len(read) == 3  # no page was read twice
    assert "read with OCR" in (state["warnings"] or "")

    hits = client.post("/api/search", json={"query": "minimum attendance seventy five percent"}).json()
    assert any("attendance" in json.dumps(hit).lower() for hit in hits)


def _clock():
    """A clock that moves a minute every time it is read."""

    now = [0.0]

    def monotonic():
        now[0] += 60
        return now[0]

    return monotonic


def test_busy_document_is_left_to_the_request_working_on_it(client, tmp_path, monkeypatch):
    from datetime import datetime

    from app.core.config import settings
    from app.database.database import SessionLocal
    from app.models.document import Document

    monkeypatch.setattr(settings, "PROCESS_INLINE", True)
    monkeypatch.setattr(settings, "INDEX_TIME_BUDGET_SECONDS", 0)
    monkeypatch.setattr(settings, "EMBED_BATCH_SIZE", 2)

    book = tmp_path / "book.txt"
    book.write_text("\n\n".join(
        f"Section {n}. Rule {n}\nThe rule number {n} applies to every student in every term."
        for n in range(1, 8)
    ))
    first = upload(client, book, content_type="text/plain")

    db = SessionLocal()
    try:
        document = db.get(Document, first["id"])
        document.heartbeat_at = datetime.utcnow()
        db.commit()
    finally:
        db.close()

    state = client.post(f"/api/documents/{first['id']}/continue").json()
    assert state["busy"] is True
    assert state["indexed_count"] == first["indexed_count"]


def test_ocr_pages_are_listed_for_admins(client, tmp_path, monkeypatch):
    from app.core.config import settings
    from app.services.ocr_service import ENGINE_GEMINI, OcrService, PageReading

    monkeypatch.setattr(settings, "PROCESS_INLINE", True)
    monkeypatch.setattr(settings, "OCR_MODE", "auto")
    monkeypatch.setattr(
        OcrService, "read_image",
        lambda self, image, tesseract_text, started=None: PageReading(
            text=tesseract_text, engine=ENGINE_GEMINI, model="fake", agreement=0.97
        ),
    )

    document = upload(client, scanned_pdf(tmp_path / "scan.pdf", PAGES[:2]))
    assert document["status"] == "ready"

    pages = client.get(f"/api/documents/{document['id']}/ocr-pages").json()
    assert [p["page"] for p in pages] == [1, 2]
    assert pages[0]["engine"] == "gemini"
    assert "Admission" in pages[0]["text"]
