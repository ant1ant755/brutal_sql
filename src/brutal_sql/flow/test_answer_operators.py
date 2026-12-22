"""Unit tests for answer_with_operators (ANT-106); no database or model.

It runs on the in-memory PreparedSchema of the ANT-74 tests with the fake
encoder, whose scores are hash noise: these tests check the wiring
(retrieval -> pipeline -> re-scoring), not which version wins. The real
model's choices are tested in runtime/test_answer_postgres.py.
"""

import inspect
import logging
from pathlib import Path

import pytest

from brutal_sql.errors import ProcessingError
from brutal_sql.flow import answer_question as module
from brutal_sql.flow.answer_question import (
    ANSWERED,
    CANNOT_ANSWER,
    Answer,
    answer,
    answer_question,
    answer_with_operators,
)
from brutal_sql.flow.test_answer_question import NOWHERE, PREPARED
from brutal_sql.runtime.hints import MatchedWords
from brutal_sql.runtime.operator import OperatorError
from brutal_sql.runtime.pipeline_model import PipelineLimits, Step, Version
from brutal_sql.scoring.test_embedder import FakeEncoder
from brutal_sql.scoring.test_index import CANDIDATES

QUESTION = CANDIDATES[0].sentence


def test_answer_holds_the_chosen_version_and_every_scored_version() -> None:
    result = answer_with_operators(PREPARED, QUESTION, 3)
    assert result.chosen is not None
    assert result.versions and result.versions[0].version == result.chosen.version
    assert result.final_score == result.chosen.score == result.versions[0].score
    scores = [scored.score for scored in result.versions]
    assert scores == sorted(scores, reverse=True)
    assert (
        result.chosen.trail.final.sentence == result.chosen.version.candidate.sentence
    )


def test_status_and_matches_are_those_of_retrieval() -> None:
    plain = answer(PREPARED, QUESTION, 3)
    result = answer_with_operators(PREPARED, QUESTION, 3)
    assert result.status == plain.status == ANSWERED
    assert result.matches == plain.matches
    assert result.best_score == plain.best_score


def test_below_min_score_cannot_answer_has_no_sql_but_keeps_its_versions() -> None:
    result = answer_with_operators(PREPARED, "what is the weather", 3, min_score=0.99)
    assert result.status == CANNOT_ANSWER
    assert result.chosen is None, "a refused question must not carry SQL to run"
    assert result.final_score is None
    assert result.versions, "the scored versions are kept as hints"


def test_no_runnable_version_cannot_answer_and_has_no_sql(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(module, "expand_candidates", lambda *args, **kwargs: [])
    result = answer_with_operators(PREPARED, QUESTION, 3, min_score=0.0)
    assert result.status == CANNOT_ANSWER
    assert result.chosen is None and result.versions == ()
    assert result.final_score is None
    assert result.matches, "the retrieved matches are still shown"


def test_an_operator_error_is_wrapped_in_a_processing_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken(*args: object, **kwargs: object) -> list:
        raise OperatorError("broken operator")

    monkeypatch.setattr(module, "expand_candidates", broken)
    with pytest.raises(ProcessingError, match="cannot apply the operators") as error:
        answer_with_operators(PREPARED, QUESTION, 3)
    assert isinstance(error.value.__cause__, OperatorError)


def test_limits_are_passed_to_the_pipeline() -> None:
    limited = answer_with_operators(
        PREPARED, QUESTION, 3, limits=PipelineLimits(max_runtime_versions=1)
    )
    assert len(limited.versions) == 1


@pytest.mark.parametrize("limits", [2, "limits", {"max_operators": 2}])
def test_answer_with_operators_refuses_bad_limits(limits: object) -> None:
    with pytest.raises(ProcessingError, match="limits must be PipelineLimits"):
        answer_with_operators(PREPARED, QUESTION, 3, limits=limits)


@pytest.mark.parametrize("question", ["", None])
def test_answer_with_operators_refuses_a_bad_question(question: object) -> None:
    with pytest.raises(ProcessingError):
        answer_with_operators(PREPARED, question, 3)


def test_answer_with_operators_refuses_what_is_not_a_prepared_schema() -> None:
    with pytest.raises(ProcessingError, match="not a PreparedSchema"):
        answer_with_operators("shop", QUESTION)


def test_answer_question_refuses_bad_limits_before_any_database_work() -> None:
    with pytest.raises(ProcessingError, match="limits must be PipelineLimits"):
        answer_question(
            NOWHERE,
            "shop",
            QUESTION,
            annotations_file=Path("missing.json"),
            work_folder=Path("."),
            encoder=FakeEncoder(),
            limits=5,
        )


def test_answer_question_takes_limits_as_an_optional_keyword() -> None:
    parameter = inspect.signature(answer_question).parameters["limits"]
    assert parameter.default is None
    assert parameter.kind is inspect.Parameter.KEYWORD_ONLY


def test_the_choice_is_logged_without_the_question(
    caplog: pytest.LogCaptureFixture,
) -> None:
    secret_question = QUESTION + " zebra-unique-word"
    with caplog.at_level(logging.INFO, logger="brutal_sql.flow.answer_question"):
        answer_with_operators(PREPARED, secret_question, 3)
    choice = [
        r.getMessage() for r in caplog.records if "chose a version" in r.getMessage()
    ]
    assert len(choice) == 1
    assert "zebra-unique-word" not in choice[0]


def test_an_answer_without_operators_has_no_chosen_version() -> None:
    plain = Answer(ANSWERED, [])
    assert plain.chosen is None and plain.versions == () and plain.final_score is None


def bare_version(
    question: str, matches: list, *args: object, **kwargs: object
) -> list[Version]:
    """The first match with no operator applied."""
    base = matches[0]
    return [Version(base.candidate, (base,), not_applicable=("where",))]


def order_limit_on_latest_2(
    question: str, matches: list, *args: object, **kwargs: object
) -> list[Version]:
    """The first match with an order_limit step on "latest 2" (0..8)."""
    base = matches[0]
    step = Step("order_limit", (MatchedWords("latest 2", 0, 8),))
    return [Version(base.candidate, (base,), (step,))]


def test_a_version_that_left_out_an_asked_operator_is_not_answered(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(module, "expand_candidates", bare_version)
    question = "customers who placed more than 1 order"
    result = answer_with_operators(PREPARED, question, 3, min_score=0.0)
    assert result.status == CANNOT_ANSWER
    assert result.chosen is None
    assert result.versions[0].version.not_applicable == ("where",)


def test_a_phrase_another_step_used_whole_is_answered(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ "latest 2 orders": the top_n_per_group hint is only "latest 2"."""
    monkeypatch.setattr(module, "expand_candidates", order_limit_on_latest_2)
    result = answer_with_operators(PREPARED, "latest 2 orders", 3, min_score=0.0)
    assert result.status == ANSWERED
    assert result.chosen is not None


def test_a_phrase_used_only_in_part_is_not_answered(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ "per employee" of the top_n_per_group hint is left unused."""
    monkeypatch.setattr(module, "expand_candidates", order_limit_on_latest_2)
    question = "latest 2 orders per employee"
    result = answer_with_operators(PREPARED, question, 3, min_score=0.0)
    assert result.status == CANNOT_ANSWER
    assert result.chosen is None
