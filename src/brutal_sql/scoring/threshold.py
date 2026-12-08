"""The score threshold: below it, a question is one the schema cannot answer.

A question whose best cosine score is under min_score probably asks about
something the schema does not hold (in the earlier prototype, a best score
under about 0.3 meant that). The comparison is inclusive: a best score equal
to min_score still answers. Callers pass their own min_score to override the
default.
"""

import math
from collections.abc import Sequence
from numbers import Real

from brutal_sql.scoring.errors import RetrievalError
from brutal_sql.scoring.retrieve import Match

DEFAULT_MIN_SCORE = 0.3
"""The lowest best score that still answers a question."""


def check_min_score(min_score: object) -> None:
    """Raise RetrievalError unless min_score is a real number from 0 to 1.

    Booleans, NaN, None and strings are refused; 0 and 1 are allowed.
    """
    is_number = isinstance(min_score, Real) and not isinstance(min_score, bool)
    if not is_number or math.isnan(min_score) or not 0 <= min_score <= 1:
        raise RetrievalError(
            f"min_score must be a number from 0 to 1, got {min_score!r}"
        )


def meets_min_score(matches: Sequence[Match], min_score: float) -> bool:
    """Return True if the best match scores at least min_score.

    matches come best first, as retrieve returns them; no matches never
    meet it. Raises RetrievalError if min_score is not a number from 0 to 1.
    """
    check_min_score(min_score)
    return bool(matches) and matches[0].score >= min_score
