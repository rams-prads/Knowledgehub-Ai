from app.services.retrieval_service import REFERENCE_RE, Hit, RetrievalService
from tests.helpers import fake_chunk


def hits(*pairs):
    return [Hit(chunk, similarity) for chunk, similarity in pairs]


def test_rrf_rewards_agreement_between_legs():
    a, b, c = fake_chunk(0), fake_chunk(1), fake_chunk(2)

    vector_leg = hits((a, 0.70), (b, 0.69), (c, 0.68))
    keyword_leg = hits((c, 0.68), (b, 0.69))

    service = object.__new__(RetrievalService)
    fused = service._fuse([vector_leg, keyword_leg], limit=3)

    ids = [hit.chunk.id for hit in fused]
    # b and c appear in both legs, so both beat a.
    assert ids[-1] == a.id
    assert set(ids[:2]) == {b.id, c.id}
    assert all(hit.score > 0 for hit in fused)


def test_rrf_respects_the_limit_and_keeps_best_similarity():
    chunk = fake_chunk(0)
    legs = [hits((chunk, 0.5)), hits((chunk, 0.8))] + [
        hits(*[(fake_chunk(i), 0.6) for i in range(1, 10)])
    ]

    service = object.__new__(RetrievalService)
    fused = service._fuse(legs, limit=4)

    assert len(fused) == 4
    assert fused[0].chunk.id == chunk.id
    assert fused[0].similarity == 0.8


def test_hit_unpacks_like_the_old_tuple():
    chunk = fake_chunk(3)
    unpacked_chunk, distance = Hit(chunk, 0.75)

    assert unpacked_chunk is chunk
    assert abs(distance - 0.25) < 1e-9


def test_reference_regex_finds_legal_references():
    found = REFERENCE_RE.findall("Under Section 12 and Ordinance 5A, see also Statute XII")

    assert [(kind.lower(), number) for kind, number in found] == [
        ("section", "12"),
        ("ordinance", "5A"),
        ("statute", "XII"),
    ]
