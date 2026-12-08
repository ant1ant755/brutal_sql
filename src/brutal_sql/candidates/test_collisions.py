"""Tests for sentence collisions and duplicate candidates (ANT-76)."""

import pytest

from brutal_sql.candidates import (
    Candidate,
    CandidateCheck,
    CandidateError,
    SentenceCollision,
    check_candidates,
    describe_check,
    drop_duplicate_candidates,
    find_sentence_collisions,
)
from brutal_sql.graph import GraphError

SENTENCE = "customer placed orders."
CUSTOMER_SQL = 'SELECT "customer"."id"\nFROM "shop"."customer" AS "customer"'
ORDERS_SQL = 'SELECT "orders"."id"\nFROM "shop"."orders" AS "orders"'


def candidate(candidate_id: str, sentence: str, sql: str) -> Candidate:
    """Return a hand-made plain candidate."""
    return Candidate(candidate_id, sentence, sql, (), "tree", "", ("t.c",))


A = candidate("tree/v0/r:customer", SENTENCE, CUSTOMER_SQL)
A_FROM_ORDERS = candidate("tree/v0/r:orders", SENTENCE, CUSTOMER_SQL)
B = candidate("tree/v1/r:customer", SENTENCE, ORDERS_SQL)
OTHER = candidate("tree/v2/r:customer", "orders were placed.", CUSTOMER_SQL)


def test_same_sentence_with_different_sql_is_a_collision() -> None:
    collisions = find_sentence_collisions([A, B])
    assert collisions == (SentenceCollision(SENTENCE, (A, B)),)
    check = check_candidates([A, B])
    assert check.collision_count == 1
    assert check.candidates == [A, B] and check.duplicates_dropped == 0


def test_same_sentence_with_same_sql_is_a_dropped_duplicate() -> None:
    check = check_candidates([A, A_FROM_ORDERS])
    assert check == CandidateCheck([A], 1, ())
    assert check.collision_count == 0
    assert find_sentence_collisions([A, A_FROM_ORDERS]) == ()


def test_mixed_group_drops_the_duplicate_and_reports_the_collision() -> None:
    check = check_candidates([A, A_FROM_ORDERS, B])
    assert check.candidates == [A, B]
    assert check.duplicates_dropped == 1
    assert check.collisions == (SentenceCollision(SENTENCE, (A, B)),)


def test_collision_found_in_raw_input_lists_one_candidate_per_sql() -> None:
    collisions = find_sentence_collisions([A, A_FROM_ORDERS, B])
    assert collisions[0].candidates == (A, B)


def test_same_sql_with_different_sentences_is_neither() -> None:
    assert check_candidates([A, OTHER]) == CandidateCheck([A, OTHER], 0, ())


def test_duplicates_keep_the_first_and_the_order() -> None:
    kept, dropped = drop_duplicate_candidates([OTHER, A, A_FROM_ORDERS, OTHER])
    assert kept == [OTHER, A] and dropped == 2


def test_empty_input_gives_nothing() -> None:
    assert check_candidates([]) == CandidateCheck([], 0, ())
    assert find_sentence_collisions(iter([])) == ()


def test_input_can_be_any_iterable() -> None:
    assert check_candidates(iter([A, B])).collision_count == 1


@pytest.mark.parametrize("bad", [None, 3, "customer placed orders.", [A, "x"]])
@pytest.mark.parametrize(
    "function", [check_candidates, drop_duplicate_candidates, find_sentence_collisions]
)
def test_bad_input_is_refused(bad: object, function: object) -> None:
    with pytest.raises(CandidateError):
        function(bad)  # type: ignore[operator]


def test_candidate_error_is_a_graph_error() -> None:
    with pytest.raises(GraphError):
        check_candidates([None])  # type: ignore[list-item]


def test_description_gives_counts_and_collision_examples() -> None:
    text = describe_check(check_candidates([A, A_FROM_ORDERS, B]))
    assert text.splitlines()[0] == (
        "2 candidates, 1 duplicates dropped, 1 sentence collisions"
    )
    assert SENTENCE in text and A.candidate_id in text and B.candidate_id in text
    assert "more" not in text


def test_description_shows_only_the_first_examples() -> None:
    pairs = [
        candidate(f"t{n}/{sql}", f"sentence {n}.", sql)
        for n in range(5)
        for sql in (CUSTOMER_SQL, ORDERS_SQL)
    ]
    text = describe_check(check_candidates(pairs), examples=2)
    assert "sentence 0." in text and "sentence 1." in text
    assert "sentence 2." not in text
    assert text.endswith("... and 3 more")
    assert "collision:" not in describe_check(check_candidates(pairs), examples=0)


def test_description_without_collisions_is_one_line() -> None:
    assert describe_check(check_candidates([A, OTHER])) == (
        "2 candidates, 0 duplicates dropped, 0 sentence collisions"
    )


@pytest.mark.parametrize("examples", [-1, 1.5, "3", None, True])
def test_description_refuses_a_bad_example_count(examples: object) -> None:
    with pytest.raises(CandidateError, match="examples"):
        describe_check(check_candidates([A]), examples)  # type: ignore[arg-type]


def test_description_refuses_what_is_not_a_check() -> None:
    with pytest.raises(CandidateError, match="CandidateCheck"):
        describe_check(([A], 0, ()))  # type: ignore[arg-type]
