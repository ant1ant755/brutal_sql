"""ANT-107 review: every fallback call is logged, a failing one too."""

import logging

import pytest

from brutal_sql.errors import ProcessingError
from brutal_sql.flow.answer_question import answer_with_operators
from brutal_sql.flow.test_answer_question import PREPARED
from brutal_sql.flow.test_fallback import Answering, Raising

WEATHER = "what is the weather"
LOGGER = "brutal_sql.flow"


def fallback_lines(caplog: pytest.LogCaptureFixture) -> list[str]:
    """Return the "Fallback for" log lines."""
    return [r.getMessage() for r in caplog.records if "Fallback for" in r.getMessage()]


def test_a_failing_fallback_is_logged_as_failed_then_raised(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.INFO, logger=LOGGER):
        with pytest.raises(ProcessingError, match="Raising failed: RuntimeError"):
            answer_with_operators(
                PREPARED, WEATHER, 3, min_score=0.99, fallback=Raising()
            )
    lines = fallback_lines(caplog)
    assert len(lines) == 1, "a failing fallback call must still be logged"
    assert lines[0].endswith("fallback failed"), "the outcome must say it failed"
    assert repr(WEATHER) in lines[0] and "best score 0." in lines[0]
    leaked = "hunter2" in caplog.text
    assert not leaked, "the fallback's own error text must not reach the log"


def test_an_answering_fallback_is_logged_as_answered(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.INFO, logger=LOGGER):
        answer_with_operators(
            PREPARED, WEATHER, 3, min_score=0.99, fallback=Answering()
        )
    lines = fallback_lines(caplog)
    assert len(lines) == 1, "one refused question gives one fallback line"
    assert lines[0].endswith("fallback answered"), "the outcome must be logged"
    assert repr(WEATHER) in lines[0] and "re-scored 0." in lines[0]


def test_no_answer_is_logged_as_gave_no_answer(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.INFO, logger=LOGGER):
        answer_with_operators(PREPARED, WEATHER, 3, min_score=0.99)
    lines = fallback_lines(caplog)
    assert len(lines) == 1 and lines[0].endswith("fallback gave no answer"), lines
