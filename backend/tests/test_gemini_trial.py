"""The Gemini search trial: right texts out, one vector for each back."""

from types import SimpleNamespace

import numpy as np
import pytest

from app.services.gemini_embedding import GeminiEmbedder
from scripts import build_trial_index


class Models:

    def __init__(self, merge=False):
        self.sent, self.merge = [], merge

    def embed_content(self, model, contents, config):
        texts = [content.parts[0].text for content in contents]
        self.sent += texts
        count = 1 if self.merge else len(texts)
        return SimpleNamespace(embeddings=[SimpleNamespace(values=[3.0, 4.0]) for _ in range(count)])


def embedder(models):
    return GeminiEmbedder(SimpleNamespace(models=models), pause=0)


def test_every_text_gets_its_own_vector_of_length_one():

    models = Models()
    found = embedder(models).embed([f"text {n}" for n in range(45)])

    assert len(found) == 45 and models.sent[44] == "text 44"
    assert found[0] == pytest.approx([0.6, 0.8])


def test_one_vector_for_several_texts_is_an_error():

    with pytest.raises(RuntimeError):
        embedder(Models(merge=True)).embed(["a", "b"])


def test_a_known_question_is_not_sent():

    models = Models()
    made = embedder(models)
    made.known = {"what is the quorum": [1.0, 0.0]}

    assert made.embed_queries(["what is the quorum"]) == [[1.0, 0.0]]
    assert models.sent == []


def test_only_the_public_rule_books_are_sent(tmp_path, monkeypatch):

    monkeypatch.setattr(build_trial_index, "CACHE", tmp_path / "cache")
    rows = [
        {"id": f"t{n}", "document_id": doc, "section_title": "S", "page_start": 1, "page_end": 1, "text": text}
        for n, (doc, text) in enumerate([("rules", "a public rule"), ("minutes", "a private matter")])
    ]
    texts = [row["text"] for row in rows]
    models = Models()

    build_trial_index.gemini_trial(rows, texts, np.eye(2), {"rules"}, tmp_path, embedder(models))

    assert any("a public rule" in text for text in models.sent)
    assert not any("a private matter" in text for text in models.sent)
    assert "a private matter" not in (tmp_path / "part.json").read_text()

    sent = len(models.sent)
    note = build_trial_index.gemini_trial(rows, texts, np.eye(2), {"rules"}, tmp_path, embedder(models))

    assert len(models.sent) == sent and "build cache" in note


def test_hindi_questions_take_the_pages_of_the_english_ones():

    from app.api.routes.bench import hindi_questions, load_questions

    rows = hindi_questions()

    assert len(rows) == 20 and all(row["expected_pages"] for row in rows)
    assert not {row["id"] for row in rows} & set(load_questions())
