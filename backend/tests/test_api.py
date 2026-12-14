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
