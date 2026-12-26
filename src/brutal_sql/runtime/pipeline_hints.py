"""Which hints and values each stage of the pipeline reads (M5.14).

stage_hints routes every hint of read_hints to the operator it names, and
adds the hints the word rules cannot give but the operators read
(the hand-offs of ANT-99 to ANT-104):

* possessive_window_hint: "the customer's previous order" (window);
* subject_window_hint: "customers who ordered ... after their previous
  order" (window, ANT-133);
* possessive_group_hint: "above the customer's average" (compare_group);
* column_hint of each WHERE hint: "salary greater than managers salary"
  (compare_group form 2);
* extreme_hint of each one-winner order_limit hint: "the most" as "=" MAX
  (compare_overall), the second reading of an ambiguous superlative;
* percent_hint: a "%" sign (ratio);
* one_per_group_hint of each order_limit hint with no n, when the question
  says "per X": "earliest order per customer" as the first order of each
  customer (top_n_per_group, ANT-123).

where_steps groups the values into WHERE steps: each value is one step, and
the two values of "between A and B" are one step together, so a range is
never half applied. A number followed by "days" is the window's when the
question asks for a previous row (ANT-103), so it is never a WHERE value.
"""

from collections.abc import Sequence

from brutal_sql.runtime.hints import Hint, MatchedWords
from brutal_sql.runtime.operators.each_words import one_per_group_hint
from brutal_sql.runtime.operators.group_value import column_hint, possessive_group_hint
from brutal_sql.runtime.operators.overall_value import extreme_hint
from brutal_sql.runtime.operators.ratio_sql import percent_hint
from brutal_sql.runtime.operators.window_filter import is_day_count
from brutal_sql.runtime.operators.window_subject import subject_window_hint
from brutal_sql.runtime.operators.window_words import possessive_window_hint
from brutal_sql.runtime.value_model import Value, ValueKind

PREVIOUS = "previous"
RANGE_COMPARISONS = (">=", "<=")


def stage_hints(question: str, hints: Sequence[Hint]) -> dict[str, tuple[Hint, ...]]:
    """Return the hints for each operator name, in the order they appear.

    Hints with the same operator, parameters and words are listed once.
    """
    found: dict[str, list[Hint]] = {}
    for hint in [*hints, *derived_hints(question, hints)]:
        listed = found.setdefault(hint.operator, [])
        if not any(_same_hint(hint, other) for other in listed):
            listed.append(hint)
    return {
        operator: tuple(sorted(listed, key=lambda hint: hint.words[0].start))
        for operator, listed in found.items()
    }


def derived_hints(question: str, hints: Sequence[Hint]) -> list[Hint]:
    """Return the hints the operators' own helpers read from the question."""
    derived = [
        possessive_window_hint(question),
        subject_window_hint(question),
        possessive_group_hint(question),
        percent_hint(question),
        *(column_hint(hint) for hint in hints),
        *(extreme_hint(hint) for hint in hints),
        *(one_per_group_hint(question, hint) for hint in hints),
    ]
    return [hint for hint in derived if hint is not None]


def _same_hint(hint: Hint, other: Hint) -> bool:
    """Return True if both hints have the same parameters and words."""
    return dict(hint.parameters) == dict(other.parameters) and hint.words == other.words


def asks_for_previous_row(window_hints: Sequence[Hint]) -> bool:
    """Return True if a window hint asks for the previous row."""
    return any(hint.parameters.get("kind") == PREVIOUS for hint in window_hints)


def where_steps(
    question: str, values: Sequence[Value], window_hints: Sequence[Hint]
) -> tuple[tuple[Value, ...], ...]:
    """Return the WHERE steps: each a value, or the two values of a range.

    With a previous-row window hint, a number of days is left out.
    """
    previous = asks_for_previous_row(window_hints)
    kept = [
        value for value in values if not (previous and is_day_count(question, value))
    ]
    steps: list[tuple[Value, ...]] = []
    for value in kept:
        if steps and is_range_pair(steps[-1], value):
            steps[-1] = (*steps[-1], value)
        else:
            steps.append((value,))
    return tuple(steps)


def is_range_pair(step: tuple[Value, ...], value: Value) -> bool:
    """Return True if value is the "<=" end of the ">=" value in step.

    Both come from one "between" phrase: they share its comparison words.
    """
    if len(step) != 1:
        return False
    low = step[0]
    return (
        (low.comparison, value.comparison) == RANGE_COMPARISONS
        and low.comparison_words is not None
        and low.comparison_words == value.comparison_words
        and low.words.start < value.words.start
    )


def value_words(value: Value) -> tuple[MatchedWords, ...]:
    """Return the value's words, after its comparison words if it has any."""
    if value.comparison_words is None:
        return (value.words,)
    return (value.comparison_words, value.words)


def window_values(values: Sequence[Value]) -> tuple[Value, ...]:
    """Return the numbers that may filter a window value, in order."""
    return tuple(value for value in values if value.kind is ValueKind.NUMBER)
