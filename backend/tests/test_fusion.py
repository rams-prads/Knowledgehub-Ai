from app.services.retrieval_service import RetrievalService
from tests.helpers import fake_chunk


def test_rrf_rewards_agreement_between_legs():
    a, b, c = fake_chunk(0), fake_chunk(1), fake_chunk(2)

    vector_leg = [(a, 0.30), (b, 0.31), (c, 0.32)]
    fts_leg = [(c, 0.32), (b, 0.31)]

    service = object.__new__(RetrievalService)
    fused = service._fuse(vector_leg, fts_leg, top_k=3)

    ids = [chunk.id for chunk, _ in fused]
    # b and c appear in both legs, so both beat a.
    assert ids[-1] == a.id
    assert set(ids[:2]) == {b.id, c.id}


def test_rrf_respects_top_k():
    chunks = [(fake_chunk(i), 0.1 * i) for i in range(10)]

    service = object.__new__(RetrievalService)

    assert len(service._fuse(chunks, [], top_k=4)) == 4
