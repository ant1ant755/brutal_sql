"""Tests for check_min_score and meets_min_score (ANT-75); no model needed."""

import math

import numpy as np
import pytest

from brutal_sql.scoring import (
    DEFAULT_MIN_SCORE,
    Match,
    RetrievalError,
    check_min_score,
    meets_min_score,
)
from brutal_sql.scoring.test_index import CANDIDATES


def matches_scoring(*scores: float) -> list[Match]:
    """Matches best first, one per score, on the shop candidates."""
    return [
        Match(CANDIDATES[rank], score, rank + 1) for rank, score in enumerate(scores)
    ]


def test_default_min_score_is_0_3() -> None:
    assert DEFAULT_MIN_SCORE == 0.3
    check_min_score(DEFAULT_MIN_SCORE)


@pytest.mark.parametrize("min_score", [0, 0.0, 0.3, 1, 1.0, np.float32(0.5)])
def test_numbers_from_0_to_1_are_accepted(min_score: float) -> None:
    check_min_score(min_score)


@pytest.mark.parametrize(
    "min_score", [-0.1, 1.5, -1, 2, math.nan, math.inf, True, False, None, "0.3"]
)
def test_other_values_are_refused(min_score: object) -> None:
    with pytest.raises(RetrievalError, match="min_score must be a number from 0 to 1"):
        check_min_score(min_score)


def test_best_score_above_min_score_meets_it() -> None:
    assert meets_min_score(matches_scoring(0.8, 0.1), 0.3)


def test_best_score_equal_to_min_score_meets_it() -> None:
    assert meets_min_score(matches_scoring(0.3, 0.1), 0.3)


def test_best_score_below_min_score_does_not_meet_it() -> None:
    assert not meets_min_score(matches_scoring(math.nextafter(0.3, 0), 0.1), 0.3)


def test_no_matches_never_meet_min_score() -> None:
    assert not meets_min_score([], 0.0)


def test_meets_min_score_refuses_a_bad_min_score() -> None:
    with pytest.raises(RetrievalError, match="min_score must be a number"):
        meets_min_score(matches_scoring(0.8), 1.5)
