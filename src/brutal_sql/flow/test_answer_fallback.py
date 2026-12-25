"""ANT-107 through answer_with_operators: hints, reason and the Fallback.

No database or model: the in-memory PreparedSchema of the ANT-74 tests with
the fake encoder (hash-noise scores), so these tests check the wiring.
"""

import dataclasses
import inspect
import logging
from pathlib import Path

import pytest

from brutal_sql.errors import ProcessingError
from brutal_sql.flow import answer_question as module
from brutal_sql.flow.answer_question import (
    ANSWERED,
    ANSWERED_BY_FALLBACK,
    CANNOT_ANSWER,
    Answer,
    answer,
    answer_question,
    answer_with_operators,
)
from brutal_sql.flow.answer_refusal import fits_question, refuse_question
from brutal_sql.flow.fallback import FallbackAnswer, NoFallback
from brutal_sql.flow.test_answer_operators import QUESTION, order_limit_on_latest_2
from brutal_sql.flow.test_answer_question import NOWHERE, PREPARED
from brutal_sql.flow.test_fallback import QUERY, Answering, Raising
from brutal_sql.runtime.answer import ScoredVersion, choose_version
from brutal_sql.runtime.answer_hints import RefusalFacts
from brutal_sql.scoring.test_embedder import FakeEncoder

WEATHER = "what is the weather"


def refused(question: str = WEATHER, **options: object) -> Answer:
    """Answer question with a min_score no candidate meets."""
    return answer_with_operators(PREPARED, question, 3, min_score=0.99, **options)


def test_below_threshold_gives_cannot_answer_three_hints_and_a_reason() -> None:
    result = refused()
    assert result.status == CANNOT_ANSWER
    assert result.chosen is None, "a refused question must not carry SQL to run"
    assert len(result.hints) == 3
    assert result.reason.startswith("no candidate above 0.99 (best ")
    assert result.reason.endswith("; closest: " + result.hints[0].sentence)
    assert result.hints[0].sentence == result.versions[0].sentence
    assert all(hint.trail.final.sentence == hint.sentence for hint in result.hints)
    assert not result.from_fallback and result.fallback is None


def test_a_fallback_answer_is_used_and_marked_as_from_the_fallback() -> None:
    answering = Answering()
    question = "orders with total amount under 7 zebra"
    result = refused(question, fallback=answering)
    assert len(answering.calls) == 1, "the fallback must be called once"
    asked, schema, top_matches = answering.calls[0]
    assert asked == question, "the fallback gets the question as asked"
    assert schema is PREPARED and top_matches == result.hints
    assert result.status == ANSWERED_BY_FALLBACK
    assert result.from_fallback and result.fallback is not None
    assert result.fallback.query is QUERY and result.fallback.source == "test"
    assert result.chosen is None, "the fallback answer is not a pipeline version"
    assert len(result.hints) == 3 and result.reason


@pytest.mark.parametrize("fallback", [None, NoFallback()])
def test_the_default_fallback_keeps_cannot_answer(fallback: object) -> None:
    result = refused(fallback=fallback)
    assert result.status == CANNOT_ANSWER
    assert result.fallback is None and not result.from_fallback
    assert result.chosen is None and len(result.hints) == 3


def test_an_answered_question_never_calls_the_fallback() -> None:
    answering = Answering()
    result = answer_with_operators(PREPARED, QUESTION, 3, fallback=answering)
    assert result.status == ANSWERED
    assert answering.calls == []
    assert result.hints == () and result.reason == "" and result.fallback is None


def test_a_failing_fallback_is_an_error_not_a_silent_refusal() -> None:
    with pytest.raises(ProcessingError, match="Raising failed"):
        refused(fallback=Raising())


@pytest.mark.parametrize("fallback", ["llm", 3, NoFallback])
def test_answer_with_operators_refuses_a_bad_fallback(fallback: object) -> None:
    with pytest.raises(ProcessingError, match="must be a Fallback"):
        answer_with_operators(PREPARED, QUESTION, 3, fallback=fallback)


def low_scores(question: str, versions: list, **kwargs: object) -> list:
    """Score every version 0.1: below min_score after re-scoring."""
    return [ScoredVersion(version, 0.1) for version in versions]


def test_a_best_version_below_min_score_after_re_scoring_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(module, "score_versions", low_scores)
    result = answer_with_operators(PREPARED, QUESTION, 3, min_score=0.3)
    assert result.best_score is not None and result.best_score >= 0.3
    assert result.status == CANNOT_ANSWER and result.chosen is None
    assert result.reason.startswith("no version above 0.3 after re-scoring (best 0.10)")


def test_no_runnable_version_gives_no_hints_and_says_so(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(module, "expand_candidates", lambda *args, **kwargs: [])
    result = answer_with_operators(PREPARED, QUESTION, 3, min_score=0.0)
    assert result.status == CANNOT_ANSWER
    assert result.hints == ()
    assert result.reason == "no runnable version of the retrieved candidates"


def test_an_unused_phrase_is_the_reason(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(module, "expand_candidates", order_limit_on_latest_2)
    result = answer_with_operators(
        PREPARED, "latest 2 orders per employee", 3, min_score=0.0
    )
    assert result.status == CANNOT_ANSWER
    assert result.reason.startswith('the closest version leaves "per employee" unused')
    assert len(result.hints) == 1


def test_every_fallback_is_logged_with_question_and_score_but_no_credentials(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    settings = dataclasses.replace(
        NOWHERE, username="zz-user-secret", password="zz-pass-secret"
    )
    monkeypatch.setattr(module, "prepare_schema", lambda *args, **kwargs: PREPARED)
    with caplog.at_level(logging.INFO, logger="brutal_sql.flow"):
        result = answer_question(
            settings,
            "shop",
            WEATHER,
            3,
            annotations_file=Path("missing.json"),
            work_folder=Path("."),
            min_score=0.99,
        )
    lines = [r.getMessage() for r in caplog.records if "Fallback for" in r.getMessage()]
    assert len(lines) == 1
    assert repr(WEATHER) in lines[0] and f"{result.best_score:.4f}" in lines[0]
    assert "gave no answer" in lines[0] and repr(result.reason) in lines[0]
    leaked = "zz-user-secret" in caplog.text or "zz-pass-secret" in caplog.text
    assert not leaked, "a database credential appeared in the log"


def test_answer_question_refuses_a_bad_fallback_before_any_database_work() -> None:
    with pytest.raises(ProcessingError, match="must be a Fallback"):
        answer_question(
            NOWHERE,
            "shop",
            QUESTION,
            annotations_file=Path("missing.json"),
            work_folder=Path("."),
            encoder=FakeEncoder(),
            fallback="llm",
        )


def test_answer_question_takes_fallback_as_an_optional_keyword() -> None:
    for function in (answer_question, answer_with_operators):
        parameter = inspect.signature(function).parameters["fallback"]
        assert parameter.default is None
        assert parameter.kind is inspect.Parameter.KEYWORD_ONLY


def test_an_answer_has_no_hints_reason_or_fallback_by_default() -> None:
    plain = Answer(ANSWERED, [])
    assert plain.hints == () and plain.reason == "" and plain.fallback is None
    assert not plain.from_fallback


def facts_of(scored: list, min_score: float = 0.3) -> RefusalFacts:
    """Return RefusalFacts of a plain question with these scored versions."""
    return RefusalFacts(1.0, min_score, scored, [], [], False)


def test_fits_question_needs_retrieval_rescoring_and_coverage() -> None:
    retrieved = answer(PREPARED, QUESTION, 3)
    version = answer_with_operators(PREPARED, QUESTION, 3).versions[0].version
    high = [ScoredVersion(version, 0.9)]
    low = [ScoredVersion(version, 0.1)]
    assert fits_question(retrieved, choose_version(high), facts_of(high))
    assert not fits_question(retrieved, choose_version(low), facts_of(low))
    assert not fits_question(retrieved, None, facts_of([]))
    unclear = dataclasses.replace(facts_of(high), unclear=True)
    assert not fits_question(retrieved, choose_version(high), unclear)
    below = dataclasses.replace(retrieved, status=CANNOT_ANSWER)
    assert not fits_question(below, choose_version(high), facts_of(high))


@pytest.mark.parametrize(
    ("retrieved", "facts"),
    [(None, facts_of([])), ("answer", facts_of([])), (Answer(ANSWERED, []), None)],
)
def test_fits_question_refuses_bad_inputs(retrieved: object, facts: object) -> None:
    with pytest.raises(ProcessingError, match="RefusalFacts"):
        fits_question(retrieved, None, facts)  # type: ignore[arg-type]


def test_refuse_question_gives_hints_reason_and_the_fallback_answer() -> None:
    retrieved = answer(PREPARED, QUESTION, 3)
    scored = list(answer_with_operators(PREPARED, QUESTION, 3).versions)
    facts = facts_of(scored, min_score=0.0)
    facts = dataclasses.replace(facts, unclear=True)
    result = refuse_question(PREPARED, QUESTION, retrieved, facts, None)
    assert result.status == CANNOT_ANSWER and result.chosen is None
    assert result.reason.startswith("the question has a negation")
    assert len(result.hints) == min(3, len({item.sentence for item in scored}))
    given = refuse_question(PREPARED, QUESTION, retrieved, facts, Answering())
    assert given.status == ANSWERED_BY_FALLBACK
    assert given.fallback == FallbackAnswer(QUERY, "test", "from a test")


def test_refuse_question_with_no_cause_is_an_error() -> None:
    retrieved = answer(PREPARED, QUESTION, 3)
    version = answer_with_operators(PREPARED, QUESTION, 3).versions[0].version
    fitting = facts_of([ScoredVersion(version, 0.9)])
    with pytest.raises(ProcessingError, match="cannot explain the refusal"):
        refuse_question(PREPARED, QUESTION, retrieved, fitting, None)


@pytest.mark.parametrize(
    ("retrieved", "facts"),
    [(None, facts_of([])), (Answer(ANSWERED, []), "facts")],
)
def test_refuse_question_refuses_bad_inputs(retrieved: object, facts: object) -> None:
    with pytest.raises(ProcessingError, match="RefusalFacts"):
        refuse_question(PREPARED, QUESTION, retrieved, facts, None)  # type: ignore
