"""Pair the values of a question with its comparison words (M5.04).

The comparison words come from the WHERE hints (M5.02). A comparison goes
with the first value after it, when only spaces or a currency sign lie
between them:

    "more than 3 orders"   -> 3 with ">"
    "after March 2024"     -> [2024-03-01, 2024-04-01) with ">"
    "between 10 and 20"    -> 10 with ">=", 20 with "<="

BETWEEN needs two values of the same kind joined by "and"; otherwise
neither is paired.
Which end of a date range a comparison uses is the WHERE operator's choice.
"""

import re
from collections.abc import Sequence

from brutal_sql.runtime.hints import Hint, MatchedWords
from brutal_sql.runtime.value_model import COMPARISONS, Value

BETWEEN = "BETWEEN"
GAP = re.compile(r"[\s$€£]*")
BETWEEN_LINK = re.compile(r"\s+and\s+", re.IGNORECASE)


def where_comparisons(hints: Sequence[Hint]) -> list[tuple[str, MatchedWords]]:
    """Return each comparison of the WHERE hints with its words, by position."""
    found = [
        (hint.parameters["comparison"], words)
        for hint in hints
        if hint.operator == "where"
        and hint.parameters.get("comparison") in (*COMPARISONS, BETWEEN)
        for words in hint.words
    ]
    return sorted(found, key=lambda pair: pair[1].start)


def pair_comparisons(
    question: str, values: Sequence[Value], hints: Sequence[Hint]
) -> list[Value]:
    """Return the values, each paired with the comparison that comes before it.

    values must be ordered by position. A value with no comparison before
    it keeps comparison None.
    """
    paired = list(values)
    for comparison, words in where_comparisons(hints):
        targets = _values_after(question, paired, words.end)
        if comparison == BETWEEN:
            _pair_between(question, paired, targets, words)
            continue
        for index in targets:
            paired[index] = paired[index].with_comparison(comparison, words)
    return paired


def _values_after(
    question: str, values: list[Value], position: int, gap: re.Pattern[str] = GAP
) -> list[int]:
    """Return the indexes of the first values after position, if gap fits.

    gap must match all the text between position and those values. Several
    values share a start when one enum span has two labels.
    """
    following = [i for i, v in enumerate(values) if v.words.start >= position]
    if not following:
        return []
    start = values[following[0]].words.start
    if not gap.fullmatch(question[position:start]):
        return []
    return [index for index in following if values[index].words.start == start]


def _pair_between(
    question: str, values: list[Value], lows: list[int], words: MatchedWords
) -> None:
    """Pair "between A and B": A gets >= and B gets <=, if A and B are alike."""
    if not lows:
        return
    low_end = values[lows[0]].words.end
    highs = _values_after(question, values, low_end, BETWEEN_LINK)
    if not highs or values[highs[0]].kind is not values[lows[0]].kind:
        return
    for index in lows:
        values[index] = values[index].with_comparison(">=", words)
    for index in highs:
        values[index] = values[index].with_comparison("<=", words)
