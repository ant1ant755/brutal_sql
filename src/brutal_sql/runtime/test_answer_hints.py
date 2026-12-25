"""ANT-107: hints and a reason for a refused question (answer_hints)."""

import pytest

from brutal_sql.candidates import Candidate
from brutal_sql.runtime import read_hints
from brutal_sql.runtime.answer import AnswerError, ScoredVersion
from brutal_sql.runtime.answer_hints import (
    DEFAULT_HINT_COUNT,
    ClosestMatch,
    RefusalFacts,
    closest_matches,
    refusal_reason,
    unused_hint_words,
    unused_numbers,
)
from brutal_sql.runtime.hints import MatchedWords
from brutal_sql.runtime.pipeline_model import Step, Version
from brutal_sql.runtime.test_answer_coverage import LATEST_2, with_steps
from brutal_sql.runtime.test_answer_values import OVER_7, SEMI, values_of
from brutal_sql.scoring.retrieve import Match


def plain_version(sentence: str) -> Version:
    """Return a runnable version with no steps whose sentence is sentence."""
    candidate = Candidate(
        candidate_id=f"orders/{sentence}",
        sentence=sentence,
        sql_template='SELECT "orders"."id"\nFROM "shop"."orders" AS "orders"',
        slots=(),
        tree_key="orders[]",
        shape_id="",
        output_columns=("orders.id",),
    )
    return Version(candidate, (Match(candidate, 0.5, 1),), ())


def scored(*pairs: tuple[str, float]) -> list[ScoredVersion]:
    """Return scored versions, one per (sentence, score), in the given order."""
    return [ScoredVersion(plain_version(text), score) for text, score in pairs]


FOUR = scored(("orders.", 0.6), ("customers.", 0.5), ("orders.", 0.4), ("items.", 0.3))


def facts(**changes: object) -> RefusalFacts:
    """Return RefusalFacts that hold no refusal cause, with changes applied."""
    values = {
        "best_score": 0.8,
        "min_score": 0.3,
        "scored": scored(("orders.", 0.7)),
        "hints": [],
        "values": [],
        "unclear": False,
    }
    values.update(changes)
    return RefusalFacts(**values)  # type: ignore[arg-type]


def test_closest_matches_are_three_distinct_sentences_with_trails() -> None:
    closest = closest_matches(FOUR)
    assert DEFAULT_HINT_COUNT == 3
    assert [match.sentence for match in closest] == ["orders.", "customers.", "items."]
    assert [match.score for match in closest] == [0.6, 0.5, 0.3]
    assert all(isinstance(match, ClosestMatch) for match in closest)
    assert closest[1].trail.final.sentence == "customers."
    assert closest[1].trail.final.score == 0.5


def test_closest_matches_hold_no_sql() -> None:
    match = closest_matches(FOUR)[0]
    assert not hasattr(match, "query"), "a hint must not carry SQL to run"


def test_fewer_versions_give_fewer_hints() -> None:
    assert closest_matches([]) == ()
    assert len(closest_matches(FOUR[:2])) == 2
    assert len(closest_matches(FOUR, 1)) == 1


@pytest.mark.parametrize("value", [None, "versions", [1], [FOUR[0].version]])
def test_closest_matches_refuses_what_is_not_scored_versions(value: object) -> None:
    with pytest.raises(AnswerError, match="ScoredVersion"):
        closest_matches(value)  # type: ignore[arg-type]


@pytest.mark.parametrize("count", [0, -1, 1.5, True, "3"])
def test_closest_matches_refuses_a_bad_count(count: object) -> None:
    with pytest.raises(AnswerError, match="count"):
        closest_matches(FOUR, count)  # type: ignore[arg-type]


def test_retrieval_below_min_score_is_named_first() -> None:
    reason = refusal_reason(facts(best_score=0.08, unclear=True))
    assert reason == "no candidate above 0.3 (best 0.08); closest: orders."


def test_no_match_at_all_is_below_min_score() -> None:
    reason = refusal_reason(facts(best_score=None, scored=[]))
    assert reason == "no candidate above 0.3 (best none)"


def test_no_runnable_version_has_no_closest_sentence() -> None:
    reason = refusal_reason(facts(scored=[]))
    assert reason == "no runnable version of the retrieved candidates"


def test_best_version_below_min_score_after_re_scoring() -> None:
    reason = refusal_reason(facts(scored=scored(("orders.", 0.21))))
    assert reason == (
        "no version above 0.3 after re-scoring (best 0.21); closest: orders."
    )


def test_an_unclear_negation_is_named() -> None:
    reason = refusal_reason(facts(unclear=True))
    assert reason.startswith("the question has a negation whose comparison")


def test_a_negated_comparison_met_by_exists_is_named() -> None:
    hints = read_hints("orders whose total amount is not more than 7")
    reason = refusal_reason(facts(scored=[ScoredVersion(SEMI, 0.7)], hints=hints))
    assert reason == (
        "the closest version meets the negated comparison with EXISTS; "
        "closest: orders."
    )


def test_an_unused_phrase_is_quoted() -> None:
    version = with_steps(Step("order_limit", (LATEST_2,)))
    hints = read_hints("latest 2 orders per employee")
    reason = refusal_reason(facts(scored=[ScoredVersion(version, 0.7)], hints=hints))
    assert reason.startswith('the closest version leaves "per employee" unused')


def test_an_unused_number_is_quoted() -> None:
    reason = refusal_reason(facts(values=values_of("7 orders")))
    assert (
        reason == 'the closest version leaves the number "7" unused; closest: orders.'
    )


def test_two_unused_numbers_are_plural() -> None:
    values = values_of("orders with total amount between 3 and 9")
    reason = refusal_reason(facts(values=values))
    assert reason.startswith('the closest version leaves the numbers "3", "9" unused')


def test_no_cause_is_an_error_not_an_invented_reason() -> None:
    with pytest.raises(AnswerError, match="no refusal cause"):
        refusal_reason(facts())


@pytest.mark.parametrize("value", [None, "facts", {"best_score": 0.1}])
def test_refusal_reason_refuses_what_is_not_facts(value: object) -> None:
    with pytest.raises(AnswerError, match="RefusalFacts"):
        refusal_reason(value)  # type: ignore[arg-type]


def test_refusal_reason_refuses_bad_scored_versions() -> None:
    with pytest.raises(AnswerError, match="ScoredVersion"):
        refusal_reason(facts(scored=["orders."]))


def test_unused_hint_words_lists_only_what_no_step_used() -> None:
    hints = read_hints("latest 2 orders per employee")
    used = with_steps(Step("order_limit", (LATEST_2,)))
    assert unused_hint_words(used, hints) == ("per employee",)
    per = MatchedWords("per employee", 16, 28)
    both = with_steps(Step("top_n_per_group", (LATEST_2, per)))
    assert unused_hint_words(both, hints) == ()
    assert unused_hint_words(with_steps(), []) == ()


@pytest.mark.parametrize(
    ("version", "hints", "message"),
    [(None, [], "Version"), ("orders", [], "Version"), (None, None, "Version")],
)
def test_unused_hint_words_refuses_a_bad_version(
    version: object, hints: object, message: str
) -> None:
    with pytest.raises(AnswerError, match=message):
        unused_hint_words(version, hints)  # type: ignore[arg-type]


@pytest.mark.parametrize("hints", [None, "latest 2", [1]])
def test_unused_hint_words_refuses_bad_hints(hints: object) -> None:
    with pytest.raises(AnswerError, match="Hint"):
        unused_hint_words(with_steps(), hints)  # type: ignore[arg-type]


def test_unused_numbers_lists_only_numbers_no_step_used() -> None:
    values = values_of(OVER_7)
    assert unused_numbers(with_steps(), values) == ("7",)
    step = Step("where", (MatchedWords("more than 7", 25, 36),))
    assert unused_numbers(with_steps(step), values) == ()
    assert unused_numbers(with_steps(), values_of("orders in January 2026")) == ()


@pytest.mark.parametrize("version", [None, "orders", 7])
def test_unused_numbers_refuses_a_bad_version(version: object) -> None:
    with pytest.raises(AnswerError, match="Version"):
        unused_numbers(version, [])  # type: ignore[arg-type]


@pytest.mark.parametrize("values", [None, "7", [7]])
def test_unused_numbers_refuses_bad_values(values: object) -> None:
    with pytest.raises(AnswerError, match="Value"):
        unused_numbers(with_steps(), values)  # type: ignore[arg-type]
