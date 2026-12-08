"""Tests for top-k retrieval with a fake encoder (ANT-74).

No model is loaded and no database is needed: the fake encoder hashes each
sentence into 8 numbers, so a question equal to a candidate's sentence gets
exactly that candidate's vector.
"""

from pathlib import Path

import pytest

from brutal_sql.candidates import Candidate
from brutal_sql.scoring import (
    EmbeddingIndex,
    Match,
    RetrievalError,
    check_question,
    embed_sentences,
    load_index,
    retrieve,
)
from brutal_sql.scoring.test_embedder import FakeEncoder
from brutal_sql.scoring.test_index import CANDIDATES, built, plain

SMALL = [
    plain("d", "customers"),
    plain("c", "orders"),
    plain("b", "orders"),
    plain("a", "products with a price"),
    plain("e", "complaints about an order"),
]


def make_index(
    candidates: list[Candidate], model_name: str = "fake-8"
) -> EmbeddingIndex:
    """An in-memory index of candidates, as build_index would write it."""
    sentences = [candidate.sentence for candidate in candidates]
    vectors = embed_sentences(sentences, FakeEncoder(model_name))
    ids = tuple(candidate.candidate_id for candidate in candidates)
    return EmbeddingIndex(ids, vectors, model_name, "sha256:c", "sha256:g")


def ask(question: str, k: int = 10, candidates: list[Candidate] = SMALL) -> list:
    index = make_index(candidates)
    return retrieve(question, index, candidates, k, encoder=FakeEncoder())


def test_question_equal_to_a_sentence_finds_that_candidate_first() -> None:
    matches = ask("products with a price")
    assert isinstance(matches[0], Match)
    assert matches[0].candidate.candidate_id == "a"
    assert matches[0].rank == 1
    assert matches[0].score == pytest.approx(1.0, abs=1e-6)
    assert all(match.score < 0.999 for match in matches[1:])


def test_question_equal_to_a_sentence_on_a_built_index(tmp_path: Path) -> None:
    candidates_file, index_file = built(tmp_path)
    index = load_index(index_file, candidates_file, FakeEncoder())
    target = CANDIDATES[len(CANDIDATES) // 2]
    others = {c.candidate_id for c in CANDIDATES if c.sentence == target.sentence}
    matches = retrieve(target.sentence, index, CANDIDATES, 3, encoder=FakeEncoder())
    assert matches[0].candidate.candidate_id == min(others)
    assert matches[0].score == pytest.approx(1.0, abs=1e-6)


def test_matches_are_sorted_by_score_then_id_with_ranks_from_one() -> None:
    matches = ask("customers who placed orders")
    keys = [(-match.score, match.candidate.candidate_id) for match in matches]
    assert keys == sorted(keys)
    assert [match.rank for match in matches] == [1, 2, 3, 4, 5]
    assert all(-1.0 <= match.score <= 1.0 for match in matches)
    assert all(isinstance(match.score, float) for match in matches)


def test_equal_scores_are_broken_by_candidate_id() -> None:
    matches = ask("orders", k=2)
    assert [m.candidate.candidate_id for m in matches] == ["b", "c"]
    assert matches[0].score == matches[1].score


@pytest.mark.parametrize("k, expected", [(1, 1), (3, 3), (5, 5), (6, 5), (100, 5)])
def test_result_has_exactly_min_of_k_and_total_entries(k: int, expected: int) -> None:
    assert len(ask("orders", k=k)) == expected


def test_top_k_is_the_head_of_the_full_ranking() -> None:
    full = [m.candidate.candidate_id for m in ask("customer orders", k=5)]
    assert [m.candidate.candidate_id for m in ask("customer orders", k=2)] == full[:2]


def test_same_question_gives_the_same_matches() -> None:
    assert ask("customer orders") == ask("customer orders")


def test_default_k_is_ten() -> None:
    candidates = [plain(f"id{n:02d}", f"sentence {n}") for n in range(12)]
    index = make_index(candidates)
    assert len(retrieve("sentence", index, candidates, encoder=FakeEncoder())) == 10


@pytest.mark.parametrize("question", ["", "   ", None, 42, ["orders"]])
def test_empty_or_non_text_question_raises(question: object) -> None:
    with pytest.raises(RetrievalError, match="question must be a non-empty string"):
        ask(question)  # type: ignore[arg-type]


@pytest.mark.parametrize("k", [0, -1, True, 1.5, "3", None])
def test_k_below_one_or_not_an_integer_raises(k: object) -> None:
    with pytest.raises(RetrievalError, match="k must be an integer of at least 1"):
        ask("orders", k=k)  # type: ignore[arg-type]


def test_index_of_another_model_raises() -> None:
    index = make_index(SMALL, model_name="other-model")
    with pytest.raises(RetrievalError, match="same model"):
        retrieve("orders", index, SMALL, encoder=FakeEncoder())


def test_index_that_is_not_an_embedding_index_raises() -> None:
    with pytest.raises(RetrievalError, match="not an EmbeddingIndex"):
        retrieve("orders", object(), SMALL, encoder=FakeEncoder())  # type: ignore


@pytest.mark.parametrize(
    "candidates",
    [SMALL[:-1], SMALL + [plain("f", "extra")], list(reversed(SMALL)), []],
    ids=["missing", "extra", "reordered", "empty"],
)
def test_candidates_that_do_not_match_the_index_ids_raise(
    candidates: list[Candidate],
) -> None:
    index = make_index(SMALL)
    with pytest.raises(RetrievalError, match="rebuild the index"):
        retrieve("orders", index, candidates, encoder=FakeEncoder())


def test_candidate_with_another_id_raises() -> None:
    index = make_index(SMALL)
    renamed = [plain("z", "customers")] + SMALL[1:]
    with pytest.raises(RetrievalError, match="do not match"):
        retrieve("orders", index, renamed, encoder=FakeEncoder())


@pytest.mark.parametrize("candidates", ["abc", None, [object()]])
def test_candidates_of_the_wrong_type_raise(candidates: object) -> None:
    with pytest.raises(RetrievalError):
        retrieve(
            "orders", make_index(SMALL), candidates, encoder=FakeEncoder()
        )  # type: ignore[arg-type]


def test_check_question_accepts_a_question_and_a_positive_k() -> None:
    assert check_question("customers who never placed an order", 1) is None


def test_check_question_refuses_k_below_one() -> None:
    with pytest.raises(RetrievalError, match="at least 1"):
        check_question("orders", 0)
