"""The trial index: searched on request, and never written to the database."""

from types import SimpleNamespace

import numpy as np

from app.core import tuning
from app.services import trial_library
from app.services.query_service import QueryPlan
from app.services.retrieval_service import RetrievalService
from app.services.trial_library import TrialLibrary, passage_label


def row(i, title, text, page):
    return {"id": f"t{i}", "document_id": "doc", "filename": "rules.txt", "chunk_index": i, "text": text,
            "section_title": title, "page_start": page, "page_end": page, "page_index": None}


ROWS = [
    row(0, "Ordinance 7: Migration of Students", "Ordinance 7: Migration of Students\nNo migration is permitted.", 138),
    row(1, "Ordinance 11: Examinations", "Ordinance 11: Examinations\nApplicability: This ordinance shall apply to "
        "all semester programmes.\nPassing marks are 40 percent.", 161),
    row(2, "Ordinance 11: Examinations › 9. Attendance", "9. Attendance\n75% attendance is required.", 165),
]


def trial():
    return TrialLibrary(ROWS, np.eye(3, dtype=np.float32))


def test_label_names_the_ordinance_and_who_it_covers():

    label = passage_label(trial().index, "t2")

    assert label.startswith("Ordinance 11: Examinations. Applies to:")
    assert "semester programmes" in label
    assert passage_label(None, "t2") == ""


def test_a_request_can_search_it_without_a_database(monkeypatch):

    monkeypatch.setitem(trial_library._loaded, "clauses", trial())
    service = RetrievalService.__new__(RetrievalService)
    service.embedding = SimpleNamespace(loaded=True, embed_queries=lambda qs: [[1.0, 0.0, 0.1]] * len(qs))
    service.reranker = SimpleNamespace(available=False, score=lambda *a: None)
    token = tuning.use(TRIAL_LIBRARY="clauses", PASSAGE_PICKER_ENABLED=False, RERANKER_ENABLED=False)

    try:
        # db=None: any database call would fail.
        result = service.retrieve(QueryPlan("migration of students", "migration of students"), None, top_k=1)
        items, whole = service.whole(None, ["Ordinance 11"])

    finally:
        tuning.reset(token)

    assert result.hits[0].chunk.page_start == 138
    assert result.hits[0].chunk.document.original_filename == "rules.txt"
    assert [h.chunk.id for h in whole] == ["t1", "t2"]


def test_normal_questions_use_the_library():

    assert trial_library.active() is None
