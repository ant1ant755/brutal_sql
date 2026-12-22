"""Unit tests for re-scoring and choosing a version (ANT-106); no database.

The fake encoder's vectors are hash noise, so a version whose sentence is
the question scores 1.0 and versions sharing a sentence score the same:
that is all these tests rely on. Scores of a real model are tested in
test_answer_postgres.py.
"""

from dataclasses import replace

import pytest

from brutal_sql.runtime.answer import (
    AnswerError,
    ChosenVersion,
    ScoredVersion,
    choose_version,
    final_query,
    score_versions,
)
from brutal_sql.runtime.hints import MatchedWords
from brutal_sql.runtime.pipeline_model import Step, Version
from brutal_sql.runtime.test_pipeline import (
    AGG_BY_CUSTOMER,
    FILTER_AND_TOP_N,
    ORDERS,
    expand,
)
from brutal_sql.scoring import EmbeddingCache, EmbeddingError
from brutal_sql.scoring.retrieve import Match
from brutal_sql.scoring.test_embedder import FakeEncoder

BASE = Match(ORDERS, 0.5, 1)
OTHER = Match(replace(ORDERS, candidate_id="other", sentence="customers."), 0.4, 2)
WHERE_STEP = Step("where", (MatchedWords("more than", 0, 9), MatchedWords("5", 10, 11)))


def version_of(match: Match, *steps: Step, sentence: str | None = None) -> Version:
    """A runnable version of match's candidate, its sentence optionally changed."""
    candidate = match.candidate
    if sentence is not None:
        candidate = replace(candidate, sentence=sentence)
    return Version(candidate=candidate, bases=(match,), steps=steps)


def test_versions_come_best_first_by_score() -> None:
    plain = version_of(BASE)
    asked = version_of(BASE, WHERE_STEP, sentence="orders, total amount over 5.")
    scored = score_versions(
        asked.candidate.sentence, [plain, asked], encoder=FakeEncoder()
    )
    assert [item.version for item in scored] == [asked, plain]
    assert scored[0].score == pytest.approx(1.0, abs=1e-6)
    assert all(-1.0 <= item.score <= 1.0 for item in scored)


def test_equal_scores_go_to_the_version_with_fewer_operators() -> None:
    more = version_of(BASE, WHERE_STEP)
    fewer = version_of(BASE)
    scored = score_versions("orders", [more, fewer], encoder=FakeEncoder())
    assert scored[0].score == scored[1].score
    assert [item.version for item in scored] == [fewer, more]


def test_agg_fill_is_not_counted_when_breaking_a_tie() -> None:
    filled = version_of(BASE, Step("agg_fill", (), "sum"))
    filtered = version_of(BASE, WHERE_STEP)
    scored = score_versions("orders", [filtered, filled], encoder=FakeEncoder())
    assert [item.version for item in scored] == [filled, filtered]


def test_equal_scores_and_operators_go_to_the_better_ranked_match() -> None:
    second = version_of(OTHER, sentence=ORDERS.sentence)
    first = version_of(BASE)
    scored = score_versions("orders", [second, first], encoder=FakeEncoder())
    assert [item.version for item in scored] == [first, second]


def test_sentences_go_through_the_cache_once() -> None:
    encoder, cache = FakeEncoder(), EmbeddingCache()
    versions = [version_of(BASE), version_of(BASE, WHERE_STEP)]
    first = score_versions("orders", versions, encoder=encoder, cache=cache)
    second = score_versions("orders", versions, encoder=encoder, cache=cache)
    assert encoder.encoded_count == 2, "question and one shared sentence"
    assert [item.score for item in first] == [item.score for item in second]


def test_no_versions_score_nothing_and_choose_nothing() -> None:
    encoder = FakeEncoder()
    assert score_versions("orders", [], encoder=encoder) == []
    assert encoder.encoded_count == 0
    assert choose_version([]) is None


def test_chosen_version_has_bound_parameters_and_a_trail() -> None:
    versions = expand(FILTER_AND_TOP_N, ORDERS)
    (top_n,) = [v for v in versions if v.operators == ("where", "top_n_per_group")]
    scored = score_versions(top_n.candidate.sentence, versions, encoder=FakeEncoder())
    chosen = choose_version(scored)
    assert isinstance(chosen, ChosenVersion)
    assert chosen.version == top_n
    assert chosen.query.parameters == {"value1": 5, "value2": 2}
    assert "%(value1)s" in chosen.query.sql and "%(value2)s" in chosen.query.sql
    assert chosen.trail.trigger_words == ("more than", "5", "latest 2", "per customer")
    assert chosen.trail.final.score == chosen.score


def test_final_query_of_a_plain_version_has_no_parameters() -> None:
    query = final_query(version_of(BASE))
    assert query.sql == ORDERS.sql_template
    assert query.parameters == {}


@pytest.mark.parametrize("question", ["", "   ", None, 3])
def test_score_versions_refuses_a_bad_question(question: object) -> None:
    with pytest.raises(AnswerError, match="question must be a non-empty string"):
        score_versions(question, [version_of(BASE)], encoder=FakeEncoder())


@pytest.mark.parametrize("versions", ["orders", None, [ORDERS], (BASE,)])
def test_score_versions_refuses_what_is_not_versions(versions: object) -> None:
    with pytest.raises(AnswerError, match="Version"):
        score_versions("orders", versions, encoder=FakeEncoder())


def test_score_versions_refuses_a_version_that_cannot_run() -> None:
    with pytest.raises(AnswerError, match="runnable"):
        score_versions(
            "orders", [Version(AGG_BY_CUSTOMER, (BASE,))], encoder=FakeEncoder()
        )


def test_score_versions_refuses_a_bad_encoder() -> None:
    with pytest.raises(EmbeddingError):
        score_versions("orders", [version_of(BASE)], encoder=object())


@pytest.mark.parametrize("scored", [None, "x", [version_of(BASE)]])
def test_choose_version_refuses_what_is_not_scored_versions(scored: object) -> None:
    with pytest.raises(AnswerError, match="ScoredVersion"):
        choose_version(scored)  # type: ignore[arg-type]


@pytest.mark.parametrize("version", [None, ORDERS])
def test_final_query_refuses_what_is_not_a_version(version: object) -> None:
    with pytest.raises(AnswerError, match="runnable Version"):
        final_query(version)  # type: ignore[arg-type]


def test_scored_version_reads_its_sentence() -> None:
    assert ScoredVersion(version_of(BASE), 0.5).sentence == ORDERS.sentence
