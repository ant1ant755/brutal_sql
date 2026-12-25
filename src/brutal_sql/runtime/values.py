"""Extract the literal values of a question for value slots (M5.04).

    extract_values("orders after March 2024 with status pending", graph)
    -> date [2024-03-01, 2024-04-01) with ">" from "after",
       enum "pending" on orders.status

Each value has its kind (number, date, enum), the words it came from with
their position, the comparison words before it (from the WHERE hints of
M5.02) and, for an enum, every column that has the label.

Spans are claimed in order: dates first, then enum labels, then numbers, so
"2024-03-01" is one date and not also 2024, 3 and 1, and "March 2024" is not
also the number 2024. A number inside the words of a hint other than WHERE
("top 3", "latest five") is that hint's N, not a value. No match gives [].

Values only ever reach SQL as bound parameters (graph/value_slot.py), and no
message here repeats the question or a value.
"""

from collections.abc import Sequence

from brutal_sql.graph import Graph
from brutal_sql.runtime.hints import Hint, read_hints
from brutal_sql.runtime.operator import OperatorError
from brutal_sql.runtime.value_comparisons import (
    pair_comparisons,
    plain_comparisons,
)
from brutal_sql.runtime.value_dates import find_dates
from brutal_sql.runtime.value_enums import find_enum_values
from brutal_sql.runtime.value_model import Value, overlaps
from brutal_sql.runtime.value_negations import is_unclear_comparison
from brutal_sql.runtime.value_numbers import find_numbers


def extract_values(
    question: str, graph: Graph, hints: Sequence[Hint] | None = None
) -> list[Value]:
    """Return the values of the question, ordered by position.

    hints defaults to read_hints(question); pass them when they are already
    read. Raises OperatorError if question is not a string, graph not a
    Graph or hints not Hint objects.
    """
    hints = _checked_input(question, graph, hints)
    claimed: list[Value] = []
    for found in (
        find_dates(question),
        find_enum_values(question, graph),
        _outside_hints(find_numbers(question), hints),
    ):
        claimed += [value for value in found if not _overlaps_any(value, claimed)]
    claimed.sort(key=lambda value: (value.words.start, str(value.value)))
    return pair_comparisons(question, claimed, hints)


def plain_question(question: str, graph: Graph) -> tuple[str, bool]:
    """Return question with "over" / "under" before a number written as the
    hint words they mean, and whether one has an unclear negation
    (value_negations.is_unclear_comparison).

    "orders with total amount under 7" gives ("orders with total amount
    less than 7", False); "total amount not much over 7" and "not after
    March 2024" give it unchanged and True. Raises OperatorError as
    extract_values does.
    """
    values = extract_values(question, graph)
    unclear = any(is_unclear_comparison(question, value, graph) for value in values)
    return plain_comparisons(question, values), unclear


def _checked_input(
    question: object, graph: object, hints: Sequence[Hint] | None
) -> list[Hint]:
    """Return the hints after checking the types of the input."""
    if not isinstance(question, str):
        raise OperatorError(f"question must be a string, got {type(question).__name__}")
    if not isinstance(graph, Graph):
        raise OperatorError(f"graph must be a Graph, got {type(graph).__name__}")
    if hints is None:
        return read_hints(question)
    if not isinstance(hints, Sequence) or not all(
        isinstance(hint, Hint) for hint in hints
    ):
        raise OperatorError("hints must be a sequence of Hint objects")
    return list(hints)


def _overlaps_any(value: Value, claimed: list[Value]) -> bool:
    """Return True if the value's words overlap a claimed value's words."""
    return any(overlaps(value.words, other.words) for other in claimed)


def _outside_hints(numbers: list[Value], hints: Sequence[Hint]) -> list[Value]:
    """Return the numbers that are not the N of a hint other than WHERE."""
    hint_words = [
        words for hint in hints if hint.operator != "where" for words in hint.words
    ]
    return [
        number
        for number in numbers
        if not any(overlaps(number.words, words) for words in hint_words)
    ]
